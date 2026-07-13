from __future__ import annotations

import logging
from pathlib import Path


def configure_logging(log_path: Path | None = None) -> Path:
    target = log_path or Path.home() / "Library/Logs/CleanApp/cleanapp.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("cleanapp")
    if not root.handlers:
        handler = logging.FileHandler(target, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    return target

