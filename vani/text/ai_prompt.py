"""Module 4.7: the AI cleanup round trip ("Copy Flagged Text + Cleanup Prompt", "Paste & Replace").

    cleanup_prompt(text, warnings, lang) -> (prompt, Ticket)
    apply_answer(text, ticket, answer) -> (new_text, Applied)    AnswerError when it cannot be used

The app never talks to an AI service itself: the user pastes the prompt into any chat AI they
like and pastes its answer back. Each flagged passage (the sentence or paragraph around the
warnings) goes in numbered markers [[1]] ... [[/1]]; the answer must give every passage back in
its markers. A passage the user edited after copying is skipped, never overwritten.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from vani.text.scan import LABELS, TextWarning, sentences

_LANG_NAMES = {"en": "English", "ta": "Tamil", "hi": "Hindi", "sa": "Sanskrit"}
_PARAGRAPH_KINDS = {"legacy_tamil"}
_SKIP_KINDS = {"no_text"}   # nothing for an AI to fix: the text is not there


class AnswerError(ValueError):
    pass


@dataclass(frozen=True)
class Passage:
    n: int
    start: int
    end: int
    text: str
    problems: tuple[str, ...]


@dataclass(frozen=True)
class Ticket:
    passages: tuple[Passage, ...]
    lang: str


@dataclass
class Applied:
    replaced: list[int] = field(default_factory=list)
    unchanged: list[int] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)   # edited since the copy

    def summary(self) -> str:
        parts = [f"{len(self.replaced)} passage{'s' if len(self.replaced) != 1 else ''} replaced"]
        if self.unchanged:
            parts.append(f"{len(self.unchanged)} given back unchanged")
        if self.skipped:
            parts.append(f"{len(self.skipped)} skipped because you edited them after copying "
                         f"({', '.join(map(str, self.skipped))})")
        return ", ".join(parts) + "."


def _rules(lang: str) -> str:
    name = _LANG_NAMES.get(lang, lang)
    return "\n".join([
        f"- Write every number, date, time, range and Roman numeral in {name} words, the way a "
        "reader would say it aloud.",
        f"- Write signs, symbols, web and e-mail addresses in {name} words, or leave them out "
        "if they add nothing when heard.",
        f"- Write words in other scripts in {name} letters, as they are pronounced.",
        *(["- Text typed in an old Tamil font (it looks like Latin letters and signs, or has been "
           "converted already) must be correct Unicode Tamil; fix any wrong letters."]
          if lang == "ta" else []),
        "- Split a very long sentence into shorter sentences, keeping every idea.",
        "- Do not change the meaning, the tone or the order of ideas. Do not add or drop "
        "anything else, and do not explain.",
    ])


def _passages(text: str, warnings: list[TextWarning]) -> list[tuple[int, int, list[TextWarning]]]:
    spans = sentences(text)
    groups: list[list] = []
    for w in sorted(warnings, key=lambda w: w.start):
        if w.kind in _SKIP_KINDS:
            continue
        if w.kind in _PARAGRAPH_KINDS or w.kind == "long_sentence":
            s, e = w.start, w.end
        else:
            s, e = w.start, w.end
            for a, b in spans:
                if a <= w.start < b or a < w.end <= b:
                    s, e = min(s, a), max(e, b)
        if groups and s < groups[-1][1]:
            groups[-1][1] = max(groups[-1][1], e)
            groups[-1][2].append(w)
        else:
            groups.append([s, e, [w]])
    return [(s, e, ws) for s, e, ws in groups]


def cleanup_prompt(text: str, warnings: list[TextWarning], lang: str) -> tuple[str, Ticket]:
    found = _passages(text, warnings)
    if not found:
        raise ValueError("There is nothing flagged to send.")
    passages = []
    for i, (s, e, ws) in enumerate(found, 1):
        probs = tuple(dict.fromkeys(f"{LABELS[w.kind]}: {w.text[:60]}" if w.kind != "long_sentence"
                                    else LABELS[w.kind] for w in ws))
        passages.append(Passage(i, s, e, text[s:e], probs))
    name = _LANG_NAMES.get(lang, lang)
    head = (f"These passages come from a {name} book that a text-to-speech voice will read aloud. "
            "Rewrite each one so that it reads correctly when spoken.\n\nRules:\n" + _rules(lang) +
            "\n\nAnswer with every passage, each between its own markers exactly as given, such as "
            "[[1]] ... [[/1]], and nothing else. If a passage needs no change, give it back as it is.\n")
    body = []
    for p in passages:
        body.append(f"(Found: {'; '.join(p.problems)})\n[[{p.n}]]{p.text}[[/{p.n}]]")
    return head + "\n" + "\n\n".join(body) + "\n", Ticket(tuple(passages), lang)


_ANSWER = re.compile(r"\[\[(\d+)\]\](.*?)\[\[/\1\]\]", re.S)


def parse_answer(answer: str) -> dict[int, str]:
    answer = re.sub(r"^```\w*\s*|\s*```$", "", answer.strip())
    return {int(m.group(1)): m.group(2).strip() for m in _ANSWER.finditer(answer)}


def apply_replacements(text: str, reps: list[tuple[int, int, str]]) -> str:
    for s, e, new in sorted(reps, reverse=True):
        text = text[:s] + new + text[e:]
    return text


def apply_answer(text: str, ticket: Ticket, answer: str) -> tuple[str, Applied]:
    got = parse_answer(answer)
    if not got:
        raise AnswerError("The pasted text has none of the [[1]] ... [[/1]] markers. Paste the AI's whole answer.")
    missing = [p.n for p in ticket.passages if p.n not in got]
    if missing:
        raise AnswerError(f"The answer is missing passage{'s' if len(missing) > 1 else ''} "
                          f"{', '.join(map(str, missing))}. Nothing was replaced; ask the AI for every passage.")
    empty = [p.n for p in ticket.passages if not got[p.n]]
    if empty:
        raise AnswerError(f"Passage {', '.join(map(str, empty))} came back empty. Nothing was replaced.")
    done, reps = Applied(), []
    for p in ticket.passages:
        new = got[p.n]
        if text[p.start:p.end] == p.text:
            s, e = p.start, p.end
        elif text.count(p.text) == 1:  # the text moved (an edit earlier on), but is unchanged
            s = text.index(p.text)
            e = s + len(p.text)
        else:
            done.skipped.append(p.n)
            continue
        if new == p.text:
            done.unchanged.append(p.n)
            continue
        reps.append((s, e, new))
        done.replaced.append(p.n)
    return apply_replacements(text, reps), done


__all__ = ["AnswerError", "Applied", "Passage", "Ticket", "apply_answer", "apply_replacements",
           "cleanup_prompt", "parse_answer"]
