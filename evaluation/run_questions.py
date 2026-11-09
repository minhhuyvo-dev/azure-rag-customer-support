"""Stellt alle Testfragen an den Agenten und speichert die Antworten für die Evaluation.

Nutzt dieselbe Funktion ask_agent() wie die Streamlit-App – getestet wird also genau
das Verhalten, das Nutzer sehen (Sprachhinweis, Suchzwang, Folgefragen).

Start im Projektordner:
    python evaluation/run_questions.py            # alle Fragen
    python evaluation/run_questions.py --limit 1  # nur die erste Frage (zum Testen)
    python evaluation/run_questions.py --ids 7 10 21  # nur bestimmte Fragen

Ergebnis: evaluation/results/answers_<Datum_Uhrzeit>.jsonl
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

# src/ in den Suchpfad aufnehmen, damit "import ask_agent" funktioniert
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from ask_agent import ask_agent  # noqa: E402

QUESTIONS_FILE = PROJECT_ROOT / "evaluation" / "test_questions.jsonl"
RESULTS_FOLDER = PROJECT_ROOT / "evaluation" / "results"


def load_questions() -> list[dict]:
    """Liest die Testfragen (eine JSON-Zeile pro Frage)."""
    with open(QUESTIONS_FILE, encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def ask_question(project_endpoint: str, agent_name: str, question: dict):
    """Stellt eine Testfrage. Bei Folgefragen werden zuerst die Vorfragen gestellt."""
    previous_response_id = None
    # "history" enthält Vorfragen (z. B. bei Frage 16), damit der Agent den Bezug kennt
    for earlier_question in question.get("history", []):
        earlier = ask_agent(project_endpoint, agent_name, earlier_question)
        previous_response_id = earlier.response_id

    return ask_agent(
        project_endpoint,
        agent_name,
        question["query"],
        previous_response_id=previous_response_id,
    )


def main():
    parser = argparse.ArgumentParser(description="Testfragen an den Agenten stellen")
    parser.add_argument("--limit", type=int, help="nur die ersten N Fragen stellen")
    # nargs="+" = eine oder mehrere Zahlen, z. B. --ids 7 10 21
    parser.add_argument("--ids", type=int, nargs="+", help="nur Fragen mit diesen IDs stellen")
    args = parser.parse_args()

    load_dotenv(PROJECT_ROOT / ".env")
    project_endpoint = os.environ["FOUNDRY_PROJECT_ENDPOINT"]
    agent_name = os.environ["AGENT_NAME"]

    questions = load_questions()
    if args.ids:
        # Nur ausgewählte Fragen – günstig, um eine Änderung an schwachen Fragen zu testen
        questions = [question for question in questions if question["id"] in args.ids]
    if args.limit:
        questions = questions[: args.limit]

    RESULTS_FOLDER.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    # Teilläufe im Dateinamen kennzeichnen, z. B. answers_…_ids-7-10-21.jsonl
    suffix = "_ids-" + "-".join(str(i) for i in args.ids) if args.ids else ""
    output_file = RESULTS_FOLDER / f"answers_{timestamp}{suffix}.jsonl"

    print(f"Stelle {len(questions)} Fragen an '{agent_name}' …\n")
    errors = 0

    # Jede Antwort sofort schreiben – bricht der Lauf ab, sind die bisherigen Ergebnisse gesichert
    with open(output_file, "w", encoding="utf-8") as file:
        for question in questions:
            print(f"[{question['id']:>2}] {question['query'][:70]}")
            try:
                result = ask_question(project_endpoint, agent_name, question)
            except Exception as error:
                # Eine fehlgeschlagene Frage soll nicht den ganzen Lauf stoppen
                print(f"     Fehler: {error}")
                errors += 1
                continue

            row = {
                "id": question["id"],
                "category": question["category"],
                "query": question["query"],
                "response": result.text,
                "context": result.context,
                "ground_truth": question["ground_truth"],
                "expected_sources": question["sources"],
                "found_sources": result.sources,
            }
            file.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"\nFertig: {len(questions) - errors} Antworten gespeichert, {errors} Fehler.")
    print(f"Datei: {output_file.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
