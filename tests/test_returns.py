"""Tests für die Rückgaberegeln in returns.py – laufen ohne Azure, kosten also nichts.

Alle Tests nutzen den festen Stichtag 12.11.2026, damit die Fristen in
data/orders.json immer gleich ausgewertet werden – egal, wann die Tests laufen.
"""

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from returns import check_order, check_return, create_return

TODAY = date(2026, 11, 12)


# --- check_return: eine Bestellung pro Regel ---

def test_normale_rueckgabe_in_deutschland_ist_erlaubt_und_kostenlos():
    result = check_return("WW-10234", "WW-BE-210", TODAY)
    assert result.allowed
    assert result.return_cost == 0.00
    assert result.label_available


def test_frist_von_30_tagen_abgelaufen():
    result = check_return("WW-10198", "WW-ZE-101", TODAY)
    assert not result.allowed
    assert "28.10.2026" in result.reason  # deutsches Datumsformat für den Kunden


def test_sale_artikel_hat_nur_14_tage_frist():
    result = check_return("WW-10211", "WW-SC-005", TODAY)
    assert not result.allowed
    assert "14 Tagen" in result.reason


def test_gaskartusche_ist_ausgeschlossen_kocher_aber_nicht():
    assert not check_return("WW-10227", "WW-KO-230", TODAY).allowed
    assert check_return("WW-10227", "WW-KO-010", TODAY).allowed


def test_oesterreich_kostet_595():
    result = check_return("WW-10230", "WW-RU-022", TODAY)
    assert result.allowed
    assert result.return_cost == 5.95


def test_schweiz_ohne_etikett():
    result = check_return("WW-10241", "WW-LI-400", TODAY)
    assert result.allowed
    assert result.return_cost is None
    assert not result.label_available


# --- check_return: Randfälle ---

def test_unbekannte_bestellung():
    assert not check_return("WW-99999", "WW-BE-210", TODAY).allowed


def test_artikel_nicht_in_bestellung():
    assert not check_return("WW-10234", "WW-ZE-101", TODAY).allowed


def test_kleinschreibung_und_leerzeichen_sind_egal():
    assert check_return(" ww-10234 ", "ww-be-210", TODAY).allowed


def test_letzter_tag_der_frist_zaehlt_noch():
    # Lieferung 02.11. + 30 Tage = 02.12. – an diesem Tag geht es noch, einen Tag später nicht mehr
    assert check_return("WW-10234", "WW-BE-210", date(2026, 12, 2)).allowed
    assert not check_return("WW-10234", "WW-BE-210", date(2026, 12, 3)).allowed


# --- check_order: alle Artikel einer Bestellung (Tool für den Agenten) ---

def test_check_order_liefert_jeden_artikel_mit_ergebnis():
    result = check_order("WW-10227", TODAY)
    assert result["found"]
    allowed = {item["article_number"]: item["allowed"] for item in result["items"]}
    assert allowed == {"WW-KO-010": True, "WW-KO-230": False}


def test_check_order_unbekannte_bestellung():
    assert not check_order("WW-99999", TODAY)["found"]


# --- create_return: speichert nur Erlaubtes ---
# tmp_path ist ein leerer Ordner, den pytest für jeden Test neu anlegt –
# so bleibt die echte data/returns.json unberührt.

def test_rueckgabe_wird_angelegt_und_gespeichert(tmp_path):
    returns_file = tmp_path / "returns.json"
    result = create_return("WW-10234", "WW-BE-210", "zu klein", TODAY, returns_file=returns_file)

    assert result["created"]
    assert result["return_id"] == "RT-0001"
    saved = json.loads(returns_file.read_text(encoding="utf-8"))
    assert saved[0]["order_id"] == "WW-10234"
    assert saved[0]["reason"] == "zu klein"


def test_nummern_laufen_fortlaufend_hoch(tmp_path):
    returns_file = tmp_path / "returns.json"
    create_return("WW-10234", "WW-BE-210", "zu klein", TODAY, returns_file=returns_file)
    second = create_return("WW-10227", "WW-KO-010", "doppelt bestellt", TODAY, returns_file=returns_file)
    assert second["return_id"] == "RT-0002"


def test_unerlaubte_rueckgabe_wird_nicht_gespeichert(tmp_path):
    # Selbst wenn der Agent das Tool mit einer abgelaufenen Bestellung aufruft: nichts wird angelegt
    returns_file = tmp_path / "returns.json"
    result = create_return("WW-10198", "WW-ZE-101", "gefällt nicht", TODAY, returns_file=returns_file)

    assert not result["created"]
    assert not returns_file.exists()
