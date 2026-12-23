"""Tests: Bei der Evaluation werden nur reine Verbindungsfehler wiederholt, nie eine Antwort."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))


def test_nur_verbindungsfehler_werden_wiederholt(monkeypatch):
    import requests
    import run_tool_checks as rtc
    monkeypatch.setattr(rtc.time, "sleep", lambda seconds: None)
    calls = []

    def flaky(endpoint, agent, query):
        calls.append(query)
        if len(calls) == 1:
            # so wie lokal gesehen: ('Connection aborted.', OSError(49, "Can't assign requested address"))
            raise requests.exceptions.ConnectionError("Connection aborted.")
        return "antwort"

    monkeypatch.setattr(rtc, "ask_agent", flaky)
    assert rtc.ask_with_connection_retry("e", "a", "Frage") == "antwort"
    assert len(calls) == 2


def test_andere_fehler_werden_nicht_wiederholt(monkeypatch):
    import run_tool_checks as rtc
    calls = []

    def broken(endpoint, agent, query):
        calls.append(query)
        raise ValueError("falsche Antwort")

    monkeypatch.setattr(rtc, "ask_agent", broken)
    with pytest.raises(ValueError):
        rtc.ask_with_connection_retry("e", "a", "Frage")
    assert len(calls) == 1


def test_verbindungsfehler_hoechstens_zweimal_wiederholt(monkeypatch):
    import requests
    import run_tool_checks as rtc
    monkeypatch.setattr(rtc.time, "sleep", lambda seconds: None)
    calls = []

    def down(endpoint, agent, query):
        calls.append(query)
        raise requests.exceptions.ConnectionError("Connection aborted.")

    monkeypatch.setattr(rtc, "ask_agent", down)
    with pytest.raises(requests.exceptions.ConnectionError):
        rtc.ask_with_connection_retry("e", "a", "Frage")
    assert len(calls) == 1 + rtc.CONNECTION_RETRIES
