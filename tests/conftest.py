"""Testkonfiguration: eigene Integration für die HA-Testumgebung auffindbar machen."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import custom_components  # noqa: E402

_path = str(ROOT / "custom_components")
if _path not in list(custom_components.__path__):
    custom_components.__path__.append(_path)
