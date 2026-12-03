"""List the standard-library and app-venv modules the voice helper imports.

The exe only contains modules PyInstaller saw imported, but the voice packages
live outside it (voice_libs) and import more of Python's standard library and a
few of the app's packages (torch.utils.tensorboard, ...). This runs one real
recitation per engine in the helper and writes what was imported from outside
voice_libs to packaging/voice_modules.txt, which vani.spec adds as hidden imports.

    python scripts\\trace_voice_modules.py          (needs the models and voice_libs)
"""

from __future__ import annotations

import json
import os
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "packaging" / "voice_modules.txt"
OUT_DISTS = ROOT / "packaging" / "voice_dists.txt"

if len(sys.argv) > 1 and sys.argv[1] == "--child":
    # Inside the helper: run the normal helper, then dump sys.modules at exit.
    import atexit

    def dump() -> None:
        stdlib = Path(sysconfig.get_paths()["stdlib"]).resolve()
        site = Path(sysconfig.get_paths()["purelib"]).resolve()
        libs = (ROOT / "voice_libs").resolve()
        names = {}
        for name, mod in list(sys.modules.items()):
            f = getattr(mod, "__file__", None)
            if not f:
                continue
            p = Path(f).resolve()
            if p.is_relative_to(libs):
                continue
            if p.is_relative_to(site):
                names[name] = "site"
            elif p.is_relative_to(stdlib):
                names[name] = "stdlib"
        Path(os.environ["VANI_TRACE_OUT"]).write_text(json.dumps(names), encoding="utf-8")

    atexit.register(dump)
    sys.path.insert(0, str(ROOT))
    from vani.voice import helper

    sys.exit(helper.main())


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from vani.engines.base_engine import TtsRequest
    from vani.engines.indicf5_engine import IndicF5Engine
    from vani.engines.parler_engine import ParlerTtsEngine
    from vani.engines.registry import get_spec
    from vani.voice.client import VoiceHelper

    trace = ROOT / "build" / "voice_trace.json"
    trace.parent.mkdir(exist_ok=True)
    env = {**os.environ, "VANI_TRACE_OUT": str(trace)}
    found: dict[str, str] = {}
    for cls, eid, lang, text in ((ParlerTtsEngine, "indic-parler-tts", "sa", "ॐ नमः शिवाय"),
                                 (IndicF5Engine, "indicf5", "ta", "அகர முதல")):
        eng = cls(get_spec(eid))
        eng._new_helper = lambda: VoiceHelper([sys.executable, __file__, "--child"], env=env)
        eng.load()
        eng.synthesize(TtsRequest(text, lang, seed=1))
        eng.unload()
        found.update(json.loads(trace.read_text(encoding="utf-8")))
    keep = sorted(n for n in found if not n.startswith(("vani", "__main__", "_distutils_hack")))
    OUT.write_text("# Modules the voice helper imports from outside voice_libs (made by\n"
                   "# scripts/trace_voice_modules.py). vani.spec adds them as hidden imports.\n"
                   + "\n".join(keep) + "\n", encoding="utf-8")
    # Their packages' metadata too: libraries check each other's versions at import
    # (datasets asks for fsspec's), and the exe keeps metadata only when told to.
    import importlib.metadata as md

    pd = md.packages_distributions()
    dists = sorted({d for n, where in found.items() if where == "site"
                    for d in pd.get(n.split(".")[0], [])})
    OUT_DISTS.write_text("# Package metadata the voice helper needs in the exe (made by\n"
                         "# scripts/trace_voice_modules.py). vani.spec copies it.\n"
                         + "\n".join(dists) + "\n", encoding="utf-8")
    print(f"{len(keep)} modules -> {OUT}; {len(dists)} packages -> {OUT_DISTS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
