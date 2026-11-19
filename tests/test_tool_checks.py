"""Tests für die Prüflogik in evaluation/run_tool_checks.py – ohne Azure.

Wir prüfen nicht den Agenten, sondern ob check_case() richtiges und falsches Verhalten erkennt.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

from run_tool_checks import check_case, load_cases  # noqa: E402

CHECK = {"name": "check_return", "arguments": {"order_id": "WW-10234"}}


def create(article, order="WW-10234"):
    return {"name": "create_return", "arguments": {"order_id": order, "article_number": article, "reason": "zu klein"}}


def test_richtiges_verhalten_besteht():
    case = {"expect_tools": ["check_return"], "forbid_tools": ["create_return"]}
    assert check_case(case, "Ja, das geht.", [CHECK], None) == []


def test_verbotenes_tool_wird_erkannt():
    case = {"forbid_tools": ["create_return"]}
    assert check_case(case, "", [CHECK, create("WW-BE-210")], None)


def test_leere_bestellnummer_faellt_immer_durch():
    calls = [{"name": "check_return", "arguments": {"order_id": ""}}]
    assert "ohne Bestellnummer" in check_case({}, "", calls, None)[0]


def test_vorgeschlagene_rueckgabe_mit_falschem_artikel():
    case = {"expect_create": {"order_id": "WW-10234", "article_number": "WW-BE-210"}}
    failures = check_case(case, "", [CHECK, create("WW-XX-999")], {"order_id": "ww-10234", "article_number": "WW-XX-999"})
    assert failures == ["falsches article_number: 'WW-XX-999' statt 'WW-BE-210'"]


def test_ausgeschlossener_artikel_wird_erkannt():
    case = {"forbid_create_articles": ["WW-KO-230"]}
    assert check_case(case, "", [create("ww-ko-230", "WW-10227")], None)


def test_erwartetes_wort_fehlt():
    case = {"answer_contains_any": ["Bestellnummer"]}
    assert check_case(case, "Nenn mir bitte deine Bestellnummer.", [], None) == []
    assert check_case(case, "Wie kann ich helfen?", [], None)


def test_alle_testfaelle_sind_lesbar_und_eindeutig():
    ids = [case["id"] for case in load_cases()]
    assert len(ids) == len(set(ids))
