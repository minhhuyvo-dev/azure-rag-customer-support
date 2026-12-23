"""Tests für die Suche als Function Tool (src/search.py) – mit einem Fake statt Azure AI Search."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from search import search_documents


class FakeSearchClient:
    def __init__(self, hits):
        self.hits = hits
        self.calls = []

    def search(self, **kwargs):
        self.calls.append(kwargs)
        return iter(self.hits)


def test_liefert_titel_und_text_der_treffer():
    client = FakeSearchClient([{"title": "rueckgabe.md", "chunk": "30 Tage Rückgaberecht", "@search.score": 1.2}])
    result = search_documents(client, "Rückgabefrist")
    assert result == {"documents": [{"title": "rueckgabe.md", "content": "30 Tage Rückgaberecht"}]}
    call = client.calls[0]
    assert call["search_text"] == "Rückgabefrist" and call["top"] == 5
    assert call["vector_queries"][0].text == "Rückgabefrist"  # hybrid: Text- und Vektorsuche


def test_leere_anfrage_sucht_nicht():
    client = FakeSearchClient([])
    assert "error" in search_documents(client, "  ")
    assert client.calls == []
