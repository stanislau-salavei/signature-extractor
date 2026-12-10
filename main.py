"""«Извлечение подписи» / Signature Extractor — entry point.

Usage: python main.py [--installer-language ru|en] [files or folders ...]
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    from core.logs import setup_logging
    path = setup_logging()                    # remarks 81, 177: this window's own log in %APPDATA%\Signature Extractor
    log = logging.getLogger("main")
    log.info("start, log %s", path)
    from ui.app import App
    app = App(argv)
    files = [Path(a) for a in argv if not a.startswith("--") and a not in ("ru", "en")]
    if files:
        app.root.after(200, lambda: app.open_paths(files))
    from ui.smoke import maybe_schedule
    maybe_schedule(app)                       # stage 6: SE_SMOKE_REPORT — self-check of the built program
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
