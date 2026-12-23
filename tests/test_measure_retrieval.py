"""Tests für evaluation/measure_retrieval.py – mit einem Fake statt Azure AI Search."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

from measure_retrieval import build_query, find_rank, measure_question, share, summarize  # noqa: E402
from run_questions import load_questions  # noqa: E402


class FakeSearchClient:
    def __init__(self, titles):
        self.titles = titles
        self.queries = []

    def search(self, **kwargs):
        self.queries.append(kwargs["search_text"])
        return iter({"title": title, "chunk": "Text"} for title in self.titles)


def test_rang_ist_der_erste_passende_abschnitt():
    # Mehrere Abschnitte aus demselben Dokument zählen einzeln, so wie der Agent sie bekommt
    assert find_rank(["versand.md"], ["produkte.md", "produkte.md", "versand.md", "versand.md"]) == 3
    assert find_rank(["versand.md", "produkte.md"], ["produkte.md", "versand.md"]) == 1
    assert find_rank(["versand.md"], ["produkte.md"]) is None
    assert find_rank(["versand.md"], []) is None


def test_frage_wird_gesucht_und_fehlende_quelle_gemeldet():
    client = FakeSearchClient(["produkte.md", "rueckgabe.md"])
    row = measure_question(client, {"id": 7, "query": "Umtausch?", "sources": ["rueckgabe.md", "versand.md"]})
    assert client.queries == ["Umtausch?"]
    assert row["rank"] == 2
    assert row["found_sources"] == ["produkte.md", "rueckgabe.md"]
    assert row["missing_sources"] == ["versand.md"]


def test_folgefrage_enthaelt_die_vorfrage():
    assert build_query({"history": ["Welches Zelt?"], "query": "Und der Versand?"}) == "Welches Zelt? Und der Versand?"


def test_kennzahlen():
    rows = [
        {"rank": 1, "expected_sources": ["a", "b"], "missing_sources": []},
        {"rank": 2, "expected_sources": ["a", "b"], "missing_sources": ["b"]},
        {"rank": 4, "expected_sources": ["a"], "missing_sources": []},
        {"rank": None, "expected_sources": ["a"], "missing_sources": ["a"]},
    ]
    assert summarize(rows) == {
        "questions": 4,
        "first_place": 1,
        "hits": 3,
        "mrr": pytest.approx((1 + 0.5 + 0.25 + 0) / 4),
        "multi_document_questions": 2,
        "multi_document_complete": 1,
    }


def test_anteil_als_text():
    assert share(18, 20) == "18/20 (90 %)"
    assert share(0, 0) == "keine Fragen"


def test_erwartete_quellen_gibt_es_als_dokument():
    # Ein Tippfehler im Dateinamen würde sonst wie ein Fehler der Suche aussehen
    documents = {path.name for path in (ROOT / "data" / "documents").glob("*.md")}
    for question in load_questions():
        assert set(question["sources"]) <= documents, f"Frage {question['id']}"
