"""Start the voice helper process and talk to it (see helper.py for the protocol).

    helper = VoiceHelper()
    helper.start()                        # waits for {"ready": true}
    helper.request({"cmd": "load", "engine": "parler"})
    helper.request({"cmd": "speak", ...}, cancel=token)   # Cancel kills the process
    helper.stop()                         # quit; the GPU memory is given back

Only the engines in vani/engines/parler_engine.py and indicf5_engine.py use this.
"""

from __future__ import annotations

import collections
import json
import logging
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

from vani.core.cancel import CancelToken, JobCancelled

log = logging.getLogger(__name__)

START_TIMEOUT_S = 120
REQUEST_TIMEOUT_S = 900


class VoiceHelperError(RuntimeError):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


def helper_command() -> list[str]:
    """How to start the helper: the console exe when built, else this Python."""
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).with_name("VaniStudioCLI.exe")), "--voice-helper"]
    return [sys.executable, "-m", "vani.voice.helper"]


class VoiceHelper:
    def __init__(self, command: list[str] | None = None, env: dict | None = None) -> None:
        self.command = command or helper_command()
        self.env = env
        self.proc: subprocess.Popen | None = None
        self._replies: queue.Queue = queue.Queue()
        self._stderr_tail: collections.deque[str] = collections.deque(maxlen=40)
        self._lock = threading.Lock()

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @property
    def pid(self) -> int | None:
        return self.proc.pid if self.proc else None

    def start(self) -> dict:
        if self.alive:
            return {"ok": True, "ready": True}
        env = dict(os.environ if self.env is None else self.env)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        log.info("Starting voice helper: %s", " ".join(self.command))
        self._replies = queue.Queue()
        self.proc = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env=env, creationflags=flags,
                                     encoding="utf-8", errors="replace", bufsize=1)
        threading.Thread(target=self._read_stdout, daemon=True, name="voice-helper-out").start()
        threading.Thread(target=self._read_stderr, daemon=True, name="voice-helper-err").start()
        first = self._wait_reply(START_TIMEOUT_S, None, "start")
        if not first.get("ok"):
            self.kill()
            raise VoiceHelperError(first.get("error", "The voice helper did not start."), first.get("kind", "error"))
        return first

    def request(self, cmd: dict, cancel: CancelToken | None = None,
                timeout: float = REQUEST_TIMEOUT_S) -> dict:
        """Send one request and return its reply. Raises VoiceHelperError for an error
        reply or a dead helper, and JobCancelled (after killing the helper) on Cancel."""
        with self._lock:
            if not self.alive:
                raise VoiceHelperError("The voice helper is not running." + self._tail(), "dead")
            try:
                self.proc.stdin.write(json.dumps(cmd, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except OSError as exc:
                raise VoiceHelperError("The voice helper stopped unexpectedly." + self._tail(), "dead") from exc
            reply = self._wait_reply(timeout, cancel, cmd.get("cmd", "?"))
        if not reply.get("ok"):
            raise VoiceHelperError(reply.get("error", "The voice helper failed."), reply.get("kind", "error"))
        return reply

    def stop(self, timeout: float = 30) -> None:
        """Ask the helper to quit; kill it if it does not. Its GPU memory is freed with it."""
        if self.proc is None:
            return
        if self.alive:
            try:
                self.proc.stdin.write('{"cmd": "quit"}\n')
                self.proc.stdin.flush()
                self.proc.wait(timeout)
            except (OSError, subprocess.TimeoutExpired):
                self.kill()
        self.proc = None

    def kill(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                pass

    def stderr_tail(self) -> str:
        return "\n".join(self._stderr_tail)

    # --------------------------------------------------------------- internals
    def _wait_reply(self, timeout: float, cancel: CancelToken | None, what: str) -> dict:
        waited = 0.0
        while True:
            if cancel is not None and cancel.is_cancelled:
                log.info("Cancel during %s: stopping the voice helper", what)
                self.kill()
                raise JobCancelled()
            try:
                return self._replies.get(timeout=0.25)
            except queue.Empty:
                waited += 0.25
            if self.proc is None or self.proc.poll() is not None:
                # It may have replied just before exiting.
                try:
                    return self._replies.get(timeout=0.5)
                except queue.Empty:
                    code = self.proc.returncode if self.proc else None
                    raise VoiceHelperError(f"The voice helper stopped (exit code {code}) during {what}."
                                           + self._tail(), "dead") from None
            if waited >= timeout:
                self.kill()
                raise VoiceHelperError(f"The voice helper took longer than {timeout:.0f} s on {what}.", "timeout")

    def _read_stdout(self) -> None:
        proc = self.proc
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self._replies.put(json.loads(line))
            except ValueError:
                log.info("voice helper (stdout): %s", line)

    def _read_stderr(self) -> None:
        proc = self.proc
        for line in proc.stderr:
            line = line.rstrip()
            if line:
                self._stderr_tail.append(line)
                log.debug("voice helper: %s", line)

    def _tail(self) -> str:
        lines = [ln for ln in self._stderr_tail if ln.strip()][-6:]
        return ("\nLast messages from the helper:\n  " + "\n  ".join(lines)) if lines else ""
