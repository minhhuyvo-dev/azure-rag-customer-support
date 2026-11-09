"""Tests für clean_answer() – laufen ohne Azure, kosten also nichts.

Start im Projektordner:  pytest
"""

import sys
from pathlib import Path

# src/ in den Suchpfad aufnehmen, damit "import ask_agent" funktioniert
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from ask_agent import clean_answer


def test_entfernt_quellenzeile_und_liefert_dateinamen():
    text = "Nein, wir liefern nur nach DE, AT und CH.\n\nQuelle: versand.md"
    answer, sources = clean_answer(text)
    assert answer == "Nein, wir liefern nur nach DE, AT und CH."
    assert sources == ["versand.md"]


def test_mehrere_quellen_und_fettschrift():
    text = "Antwort.\n**Quelle:** versand.md, rueckgabe.md"
    answer, sources = clean_answer(text)
    assert answer == "Antwort."
    assert sources == ["versand.md", "rueckgabe.md"]


def test_quelle_am_ende_des_absatzes():
    text = "Es eignet sich fürs Camping mit dem Auto. Quelle: produkte.md"
    answer, sources = clean_answer(text)
    assert answer == "Es eignet sich fürs Camping mit dem Auto."
    assert sources == ["produkte.md"]


def test_quellen_mit_und_verbunden():
    answer, sources = clean_answer("Antwort. Quellen: versand.md und rueckgabe.md.")
    assert answer == "Antwort."
    assert sources == ["versand.md", "rueckgabe.md"]


def test_komplett_fette_quellenzeile():
    # Fall aus dem Evaluationslauf: "**Quelle: …**" hinterließ verwaiste Sternchen
    answer, sources = clean_answer("Garantie 5 Jahre.\n\n**Quelle: garantie.md, produkte.md**")
    assert answer == "Garantie 5 Jahre."
    assert sources == ["garantie.md", "produkte.md"]


def test_englische_quellenzeile():
    answer, sources = clean_answer("Yes, we ship to Switzerland.\n\nSource: versand.md")
    assert answer == "Yes, we ship to Switzerland."
    assert sources == ["versand.md"]


def test_entfernt_zitat_marker():
    answer, sources = clean_answer("Nach Frankreich liefern wir nicht.【5:0†source】")
    assert answer == "Nach Frankreich liefern wir nicht."
    assert sources == []


def test_text_ohne_quelle_bleibt_unveraendert():
    text = "Dazu steht leider nichts in meinen Unterlagen."
    assert clean_answer(text) == (text, [])
