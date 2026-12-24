"""Gemeinsame Einstellungen für alle Tests – pytest lädt diese Datei automatisch."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import returns


@pytest.fixture(autouse=True)
def empty_returns_file(monkeypatch, tmp_path):
    """Jeder Test startet ohne gespeicherte Rückgaben und berührt nie die echte data/returns.json.

    Sonst würden Tests scheitern, sobald man in der App selbst eine Rückgabe angelegt hat.
    """
    monkeypatch.setattr(returns, "RETURNS_FILE", tmp_path / "returns.json")
