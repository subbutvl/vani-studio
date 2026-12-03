"""A stand-in for vani.voice.helper that speaks a tone instead of a voice (no AI, no GPU).

Same protocol. 0.05 s of tone per character of text. Special texts:
SILENT -> an error reply, CRASH -> the process exits, SLOW -> waits 60 s.
"ping" also returns the history of load requests.
"""

import json
import os
import sys
import time

import numpy as np
import soundfile as sf


def main() -> int:
    loads = []
    current = None

    def reply(obj):
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    reply({"ok": True, "ready": True})
    for line in sys.stdin:
        req = json.loads(line)
        cmd = req.get("cmd")
        if cmd == "ping":
            reply({"ok": True, "loads": loads, "current": current, "pid": os.getpid()})
        elif cmd == "load":
            loads.append(req["engine"])
            current = req["engine"]
            reply({"ok": True, "engine": current, "vram": {"peak_gb": 0.5}})
        elif cmd == "speak":
            text = req["text"]
            if text == "SILENT":
                reply({"ok": False, "error": "The voice produced silence for this text.", "kind": "silent"})
                continue
            if text == "CRASH":
                print("fake helper: crashing on purpose", file=sys.stderr, flush=True)
                os._exit(3)
            if text == "SLOW":
                time.sleep(60)
            if current == "indicf5" and not (req.get("ref_wav") and os.path.isfile(req["ref_wav"])):
                reply({"ok": False, "error": "IndicF5 needs a reference voice clip.", "kind": "bad_request"})
                continue
            secs = 0.05 * len(text)
            if text.startswith("STOPS-EARLY") and (req.get("seed") or 0) < 1000:
                secs = 0.05  # like a model that gives up after a syllable
            t = np.arange(int(secs * 44100)) / 44100
            tone = (0.3 * np.sin(2 * np.pi * (220 + (req.get("seed") or 0) % 200) * t)).astype(np.float32)
            sf.write(req["out"], np.stack([tone, tone], 1), 44100, subtype="PCM_16")
            reply({"ok": True, "path": req["out"], "seconds": round(secs, 2), "seed": req.get("seed"),
                   "engine": current, "speed": req.get("speed"), "description": req.get("description"),
                   "vram": {"peak_gb": 0.7}})
        elif cmd == "unload":
            current = None
            reply({"ok": True})
        elif cmd == "quit":
            reply({"ok": True, "bye": True})
            return 0
        else:
            reply({"ok": False, "error": "unknown", "kind": "bad_request"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
