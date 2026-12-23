"""Dokumentensuche als eigenes Werkzeug (search_documents) für den Agenten.

Früher hat Foundry die Suche selbst ausgeführt (eingebautes Azure-AI-Search-Tool). Das ließ sich aber
nicht allein freigeben: tool_choice "allowed_tools" akzeptiert nur Funktionen und MCP-Werkzeuge, nicht
azure_ai_search (Fehler 400, getestet am 23.12.2026). Als Funktion kann der Code jetzt festlegen,
dass der Agent ohne Bestellnummer nur suchen darf – das Rückgabe-Werkzeug ist dann gar nicht wählbar.

Die Suche selbst ist dieselbe wie vorher: hybride Suche (Vektor + Stichwort) im selben Index, 5 Treffer.
Den Suchtext wandelt Azure AI Search mit dem Vectorizer des Index in einen Vektor um.

Rechte: Wer die App oder die Evaluation startet (az login bzw. der CI-Ausweis), braucht auf dem
Search-Dienst die Rolle "Search Index Data Reader".
"""

import os

from azure.identity import DefaultAzureCredential
from azure.search.documents import SearchClient
from azure.search.documents.models import VectorizableTextQuery

TOP_K = 5  # wie vorher beim eingebauten Tool: die 5 besten Abschnitte
VECTOR_FIELD = "text_vector"  # Feldnamen, die der Assistent "Import and vectorize data" anlegt
TEXT_FIELD = "chunk"
TITLE_FIELD = "title"

_client = None  # wird beim ersten Aufruf angelegt und dann wiederverwendet


def search_client(project) -> SearchClient:
    """SearchClient für den Index. Die Adresse des Search-Dienstes steht in der Projekt-Connection."""
    global _client
    if _client is None:
        endpoint = project.connections.get(os.environ["SEARCH_CONNECTION_NAME"]).target
        _client = SearchClient(endpoint, os.environ["SEARCH_INDEX_NAME"], DefaultAzureCredential())
    return _client


def search_documents(client, query: str, top: int = TOP_K) -> dict:
    """Sucht passende Abschnitte. Ergebnis wie beim eingebauten Tool: {"documents": [{"title", "content"}]}."""
    query = (query or "").strip()
    if not query:
        return {"error": "Leere Suchanfrage. Formuliere einen Suchbegriff."}
    results = client.search(
        search_text=query,
        vector_queries=[VectorizableTextQuery(text=query, k_nearest_neighbors=top, fields=VECTOR_FIELD)],
        select=[TITLE_FIELD, TEXT_FIELD],
        top=top,
    )
    return {"documents": [{"title": r.get(TITLE_FIELD), "content": r.get(TEXT_FIELD)} for r in results]}
