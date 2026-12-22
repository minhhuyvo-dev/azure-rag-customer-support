"""Tests für das Nachholen fehlender Richter-Noten in evaluation/evaluate.py – ohne Azure.

Hintergrund: Im Lauf vom 22.12.2026 lieferte der Groundedness-Richter für Frage 22 keine Note
("Evaluator returned invalid output"). Solche Ausfälle werden einmalig nachgeholt,
vorhandene Noten dürfen dabei aber nie ersetzt werden.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evaluation"))

from evaluate import find_missing, merge_missing  # noqa: E402
import evaluate  # noqa: E402
import pytest  # noqa: E402


def item(qid, **scores):
    return {
        "datasource_item": {"id": qid},
        "results": [{"name": name, "score": score} for name, score in scores.items()],
    }


def test_fehlende_noten_werden_gefunden():
    items = [item(1, groundedness=5.0, relevance=4.0), item(22, groundedness=None, relevance=None)]
    assert find_missing(items) == {22: ["groundedness", "relevance"]}


def test_ohne_fehlende_noten_gibt_es_nichts_zu_wiederholen():
    assert find_missing([item(1, groundedness=5.0)]) == {}


def test_nur_fehlende_noten_werden_uebernommen():
    items = [item(22, groundedness=None, relevance=4.0)]
    retry = [item(22, groundedness=5.0, relevance=1.0)]  # neue Relevance-Note muss ignoriert werden

    recovered = merge_missing(items, retry, attempt=1)

    assert recovered == [(22, "groundedness")]
    results = {r["name"]: r for r in items[0]["results"]}
    assert results["groundedness"]["score"] == 5.0
    assert results["groundedness"]["retried"] == 1
    assert results["relevance"]["score"] == 4.0
    assert "retried" not in results["relevance"]


def test_erneut_fehlende_note_bleibt_fehlend():
    items = [item(22, groundedness=None)]
    assert merge_missing(items, [item(22, groundedness=None)], attempt=1) == []
    assert find_missing(items) == {22: ["groundedness"]}


def test_unbekannte_frage_im_wiederholungslauf_wird_ignoriert():
    items = [item(22, groundedness=None)]
    assert merge_missing(items, [item(99, groundedness=5.0)], attempt=1) == []


class _FakeRuns:
    def __init__(self, statuses):
        self.statuses = list(statuses)

    def retrieve(self, run_id, eval_id):
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return type("Run", (), {"status": status})()


class _FakeClient:
    def __init__(self, statuses):
        self.evals = type("Evals", (), {"runs": _FakeRuns(statuses)})()


class _FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_wait_for_run_gibt_fertigen_lauf_zurueck():
    clock = _FakeClock()
    run = evaluate.wait_for_run(_FakeClient(["queued", "in_progress", "completed"]), "e", "r",
                                clock=clock, sleep=clock.sleep)
    assert run.status == "completed"


def test_wait_for_run_bricht_nach_frist_ab_statt_endlos_zu_warten():
    clock = _FakeClock()
    with pytest.raises(SystemExit, match="nach 1 Minuten"):
        evaluate.wait_for_run(_FakeClient(["in_progress"]), "e", "r", max_wait_minutes=1,
                              clock=clock, sleep=clock.sleep)
    assert clock.now <= 70  # hat nach etwa einer Minute aufgegeben
