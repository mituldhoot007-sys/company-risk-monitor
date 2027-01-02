"""How each share has done, why it moved and its chances for the next year."""
import json, pathlib


def method(root=pathlib.Path(__file__).resolve().parent.parent):
    """The version number of the way of learning in use. It changes when a challenger wins (see learn.py)."""
    return json.loads((root / "data/outlook/learning.json").read_text())["versions"][-1]["method"]
