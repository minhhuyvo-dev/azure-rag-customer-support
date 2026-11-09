"""Tests für detect_language() – laufen ohne Azure, kosten also nichts."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from ask_agent import detect_language


def test_englische_quellenzeile_ergibt_englisch():
    assert detect_language("Yes, we ship to Switzerland.\n\nSource: versand.md") == "en"


def test_mehrere_englische_quellen_fett():
    assert detect_language("Answer.\n**Sources:** versand.md, rueckgabe.md") == "en"


def test_deutsche_quellenzeile_ergibt_deutsch():
    assert detect_language("Ja, wir liefern in die Schweiz.\n\nQuelle: versand.md") == "de"


def test_ohne_quellenzeile_gilt_deutsch():
    assert detect_language("Dazu steht leider nichts in meinen Unterlagen.") == "de"


def test_wort_source_im_satz_zaehlt_nicht():
    # Nur "Source:" mit Doppelpunkt ist die Quellenzeile, nicht das Wort im Fließtext
    assert detect_language("Die Open-Source-Lizenz gilt hier nicht. Quelle: garantie.md") == "de"
