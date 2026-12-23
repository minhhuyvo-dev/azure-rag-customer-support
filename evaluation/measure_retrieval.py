"""Misst die Qualität der Suche getrennt vom Agenten.

Die Foundry Evaluations bewerten nur die fertige Antwort. Hier läuft nur die Suche: dieselbe Funktion
search_documents() wie in der App, ohne Agent und ohne KI-Richter. So sieht man bei einer schlechten
Antwort, ob schon die Suche das falsche Dokument geliefert hat.

Maßstab sind die erwarteten Quellen ("sources") in test_questions.jsonl. Fragen ohne erwartete Quelle
zählen nicht mit, denn dort gibt es kein richtiges Dokument.

Kennzahlen (Rang = Position des ersten Abschnitts aus einem erwarteten Dokument):
    Platz 1:   Anteil der Fragen, bei denen der oberste Abschnitt aus einem erwarteten Dokument stammt
    Hit Rate:  Anteil der Fragen mit mindestens einem erwarteten Dokument unter den Treffern
    MRR:       Mittelwert von 1/Rang (Platz 1 = 1, Platz 2 = 0,5, nicht gefunden = 0)
    Alle Dokumente gefunden: nur für Fragen, die mehrere Dokumente brauchen

Grenzen:
- Der Index ist sehr klein, und die Suche liefert 5 Abschnitte. Eine hohe Hit Rate ist daher fast
  selbstverständlich. Aussagekräftiger sind Platz 1 und MRR.
- Gesucht wird mit der Frage im Wortlaut. In der App formuliert der Agent die Suchanfrage selbst,
  seine Treffer können deshalb abweichen.
- Geprüft wird das Dokument, nicht ob genau der richtige Abschnitt daraus gefunden wurde.

Start im Projektordner:
    python evaluation/measure_retrieval.py

Ergebnis: evaluation/results/retrieval_<Datum_Uhrzeit>.json
"""

import json
import os
import sys
from datetime import datetime
from pathlib import Path

from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

# src/ in den Suchpfad aufnehmen, damit "import search" funktioniert
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from run_questions import load_questions  # noqa: E402
from search import TOP_K, search_client, search_documents  # noqa: E402

RESULTS_FOLDER = PROJECT_ROOT / "evaluation" / "results"


def build_query(question: dict) -> str:
    """Suchtext einer Testfrage. Folgefragen sind ohne die Vorfrage unverständlich, deshalb steht sie davor."""
    return " ".join([*question.get("history", []), question["query"]])


def find_rank(expected: list[str], found: list[str]) -> int | None:
    """Position (ab 1) des ersten Treffers aus einem erwarteten Dokument, None = nicht gefunden."""
    for position, title in enumerate(found, start=1):
        if title in expected:
            return position
    return None


def measure_question(client, question: dict) -> dict:
    """Führt die Suche für eine Testfrage aus und vergleicht die Treffer mit den erwarteten Quellen."""
    query = build_query(question)
    found = [document["title"] for document in search_documents(client, query)["documents"]]
    return {
        "id": question["id"],
        "query": query,
        "expected_sources": question["sources"],
        "found_sources": found,  # ein Eintrag pro Abschnitt, bester zuerst
        "rank": find_rank(question["sources"], found),
        "missing_sources": [source for source in question["sources"] if source not in found],
    }


def summarize(rows: list[dict]) -> dict:
    """Berechnet die Kennzahlen über alle gewerteten Fragen."""
    ranks = [row["rank"] for row in rows]
    several = [row for row in rows if len(row["expected_sources"]) > 1]
    return {
        "questions": len(rows),
        "first_place": sum(rank == 1 for rank in ranks),
        "hits": sum(rank is not None for rank in ranks),
        "mrr": sum(1 / rank for rank in ranks if rank) / len(rows),
        "multi_document_questions": len(several),
        "multi_document_complete": sum(not row["missing_sources"] for row in several),
    }


def share(count: int, total: int) -> str:
    """Zum Beispiel "18/20 (90 %)"."""
    return f"{count}/{total} ({count / total:.0%})".replace("%", " %") if total else "keine Fragen"


def main():
    load_dotenv(PROJECT_ROOT / ".env")

    questions = load_questions()
    scored = [question for question in questions if question["sources"]]
    skipped = [question["id"] for question in questions if not question["sources"]]

    print(f"Suche für {len(scored)} Testfragen, je {TOP_K} Treffer …\n")
    rows = []
    # Ein Fehler bricht die Messung ab: Kennzahlen über nur einen Teil der Fragen wären irreführend
    with AIProjectClient(
        endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"], credential=DefaultAzureCredential()
    ) as project:
        client = search_client(project)
        for question in scored:
            row = measure_question(client, question)
            rows.append(row)
            rank = f"Platz {row['rank']}" if row["rank"] else "nicht gefunden"
            print(f"[{row['id']:>2}] {rank:<14} {question['query'][:60]}")
            if row["rank"] != 1 or row["missing_sources"]:
                print(f"     erwartet: {', '.join(row['expected_sources'])}")
                print(f"     Treffer:  {', '.join(map(str, row['found_sources']))}")

    summary = summarize(rows)
    total = summary["questions"]
    print(f"\nPlatz 1:                 {share(summary['first_place'], total)}")
    print(f"MRR:                     {summary['mrr']:.2f}")
    print(f"Hit Rate (Top {TOP_K}):        {share(summary['hits'], total)}")
    print(
        "Alle Dokumente gefunden: "
        f"{share(summary['multi_document_complete'], summary['multi_document_questions'])}"
        " – nur Fragen, die mehrere Dokumente brauchen"
    )
    print(f"Nicht gewertet (kein passendes Dokument): Fragen {', '.join(map(str, skipped))}")

    RESULTS_FOLDER.mkdir(exist_ok=True)
    output_file = RESULTS_FOLDER / f"retrieval_{datetime.now():%Y-%m-%d_%H-%M}.json"
    result = {"top_k": TOP_K, "summary": summary, "skipped_ids": skipped, "questions": rows}
    output_file.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nDatei: {output_file.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
