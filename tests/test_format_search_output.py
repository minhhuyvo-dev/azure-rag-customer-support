"""Tests für format_search_output() – laufen ohne Azure, kosten also nichts."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from ask_agent import format_search_output


def test_macht_aus_json_lesbaren_text():
    # Aufbau wie im echten Suchergebnis (gekürzt)
    raw = json.dumps(
        {
            "documents": [
                {"id": "abc", "content": "Zahlung per PayPal möglich.\n", "title": "zahlung.md", "score": 0.03},
                {"id": "def", "content": "Lieferung nur nach DE, AT, CH.", "title": "versand.md", "score": 0.02},
            ],
            "get_urls": ["https://example"],
        }
    )
    assert format_search_output(raw) == (
        "[zahlung.md]\nZahlung per PayPal möglich.\n\n[versand.md]\nLieferung nur nach DE, AT, CH."
    )


def test_unerwartetes_format_bleibt_unveraendert():
    assert format_search_output("kein JSON") == "kein JSON"
