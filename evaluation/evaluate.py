"""Bewertet die gesammelten Antworten mit Foundry Evaluations.

Ablauf:
1. Antwortdatei aus run_questions.py einlesen (standardmäßig die neueste)
2. Evaluation in Foundry anlegen: welche Felder es gibt und welche Evaluatoren bewerten
3. Lauf starten – ein Richter-Modell bewertet jede Antwort mit 1–5 Punkten
4. Auf das Ergebnis warten. Hat der Richter für eine Antwort keine Note geliefert (z. B. "Evaluator
   returned invalid output"), nur diese Antwort erneut bewerten lassen – höchstens MAX_RETRIES Mal.
   Vorhandene Noten werden dabei nicht ersetzt.
5. Durchschnitte ausgeben und alles als JSON speichern

Start im Projektordner:
    python evaluation/evaluate.py                                   # neueste Antwortdatei
    python evaluation/evaluate.py evaluation/results/answers_….jsonl  # bestimmte Datei
"""

import argparse
import json
import os
import time
from pathlib import Path

from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import TestingCriterionAzureAIEvaluator
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv
from openai.types.eval_create_params import DataSourceConfigCustom
from openai.types.evals.create_eval_jsonl_run_data_source_param import (
    CreateEvalJSONLRunDataSourceParam,
    SourceFileContent,
    SourceFileContentContent,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESULTS_FOLDER = PROJECT_ROOT / "evaluation" / "results"

# Wie oft eine fehlende Note nachgeholt wird. Klein halten: Jeder Versuch ist ein eigener Lauf
# (wenige Cent, ein paar Minuten). Fehlt die Note danach immer noch, bleibt das Quality Gate rot.
MAX_RETRIES = 2
# Spätestens nach so vielen Minuten aufgeben, statt endlos auf Foundry zu warten.
# Ein normaler Bewertungslauf dauert etwa 1–2 Minuten.
MAX_WAIT_MINUTES = 15


def build_testing_criteria(judge_model: str) -> list:
    """Die drei Evaluatoren. data_mapping sagt jedem, welches Feld welche Eingabe ist."""
    judge = {"deployment_name": judge_model}  # das Modell, das als "Richter" bewertet
    return [
        # Groundedness: Ist die Antwort durch die Suchergebnisse gedeckt – nichts erfunden?
        TestingCriterionAzureAIEvaluator(
            type="azure_ai_evaluator",
            name="groundedness",
            evaluator_name="builtin.groundedness",
            initialization_parameters=judge,
            data_mapping={
                "query": "{{item.query}}",
                "response": "{{item.response}}",
                "context": "{{item.context}}",
            },
        ),
        # Relevance: Beantwortet die Antwort die gestellte Frage?
        TestingCriterionAzureAIEvaluator(
            type="azure_ai_evaluator",
            name="relevance",
            evaluator_name="builtin.relevance",
            initialization_parameters=judge,
            data_mapping={"query": "{{item.query}}", "response": "{{item.response}}"},
        ),
        # Response Completeness: Fehlt etwas Wichtiges gegenüber der erwarteten Antwort?
        TestingCriterionAzureAIEvaluator(
            type="azure_ai_evaluator",
            name="response_completeness",
            evaluator_name="builtin.response_completeness",
            initialization_parameters=judge,
            data_mapping={"response": "{{item.response}}", "ground_truth": "{{item.ground_truth}}"},
        ),
    ]


def find_latest_answers_file() -> Path:
    files = sorted(RESULTS_FOLDER.glob("answers_*.jsonl"))
    if not files:
        raise SystemExit("Keine Antwortdatei gefunden. Zuerst evaluation/run_questions.py ausführen.")
    return files[-1]


def load_rows(answers_file: Path) -> list[dict]:
    """Liest die Antworten und behält nur die Felder, die die Evaluatoren brauchen."""
    with open(answers_file, encoding="utf-8") as file:
        rows = [json.loads(line) for line in file if line.strip()]
    keep = ("id", "category", "query", "response", "context", "ground_truth")
    return [{key: row[key] for key in keep} for row in rows]


def wait_for_run(openai_client, eval_id: str, run_id: str, max_wait_minutes: float = MAX_WAIT_MINUTES,
                 poll_seconds: float = 10, clock=time.monotonic, sleep=time.sleep):
    """Fragt alle 10 Sekunden nach, bis der Lauf fertig ist – aber höchstens max_wait_minutes lang."""
    deadline = clock() + max_wait_minutes * 60
    while True:
        run = openai_client.evals.runs.retrieve(run_id=run_id, eval_id=eval_id)
        if run.status in ("completed", "failed", "canceled"):
            return run
        if clock() >= deadline:
            raise SystemExit(
                f"Foundry-Bewertung {run_id} ist nach {max_wait_minutes:g} Minuten noch nicht fertig "
                f"(Status: {run.status}). Abbruch, damit der Lauf nicht endlos wartet."
            )
        print(f"  Status: {run.status} …")
        sleep(poll_seconds)


def question_id(item: dict):
    """Fragenummer einer Ergebniszeile (steht in den mitgeschickten Daten)."""
    return (item.get("datasource_item") or {}).get("id")


def find_missing(output_items: list[dict]) -> dict:
    """Welche Antworten haben bei welchem Evaluator keine Note? Ergebnis z. B. {22: ["groundedness"]}."""
    missing = {}
    for item in output_items:
        for result in item.get("results") or []:
            if result.get("score") is None:
                missing.setdefault(question_id(item), []).append(result["name"])
    return missing


def merge_missing(output_items: list[dict], retry_items: list[dict], attempt: int) -> list[tuple]:
    """Übernimmt aus dem Wiederholungslauf nur Noten, die vorher gefehlt haben.

    Vorhandene Noten bleiben unverändert – sonst könnte man so lange wiederholen, bis eine Note gefällt.
    Übernommene Ergebnisse bekommen "retried": <Versuch>, damit man es später sieht.
    Gibt die nachgeholten Paare (Frage, Evaluator) zurück.
    """
    by_id = {question_id(item): item for item in output_items}
    recovered = []
    for retry_item in retry_items:
        original = by_id.get(question_id(retry_item))
        if original is None:
            continue
        for new in retry_item.get("results") or []:
            if new.get("score") is None:
                continue
            for index, old in enumerate(original.get("results") or []):
                if old.get("name") == new.get("name") and old.get("score") is None:
                    original["results"][index] = {**new, "retried": attempt}
                    recovered.append((question_id(original), new["name"]))
    return recovered


def run_evaluation(openai_client, eval_id: str, rows: list[dict], name: str) -> tuple:
    """Startet einen Lauf mit den Zeilen (inline mitgeschickt) und gibt (Lauf, Ergebnisse je Antwort) zurück."""
    # Die Daten schicken wir direkt mit, so bleiben in Foundry keine hochgeladenen Datasets zum Aufräumen zurück
    run = openai_client.evals.runs.create(
        eval_id=eval_id,
        name=name,
        data_source=CreateEvalJSONLRunDataSourceParam(
            type="jsonl",
            source=SourceFileContent(
                type="file_content",
                content=[SourceFileContentContent(item=row) for row in rows],
            ),
        ),
    )
    print(f"Lauf gestartet (ID {run.id}, {len(rows)} Antworten), das dauert einige Minuten.")

    run = wait_for_run(openai_client, eval_id, run.id)
    print(f"Status: {run.status}")
    if run.status != "completed":
        raise SystemExit(f"Lauf nicht erfolgreich: {run.model_dump().get('error')}")

    items = [item.model_dump() for item in openai_client.evals.runs.output_items.list(run_id=run.id, eval_id=eval_id)]
    return run, items


def summarize(output_items: list[dict]) -> dict:
    """Berechnet je Evaluator den Durchschnitt (1–5) und wie viele Antworten bestanden haben."""
    summary = {}
    for item in output_items:
        for result in item.get("results", []):
            stats = summary.setdefault(result["name"], {"scores": [], "passed": 0, "errors": 0})
            if result.get("score") is None:
                stats["errors"] += 1
                continue
            stats["scores"].append(result["score"])
            stats["passed"] += 1 if result.get("passed") else 0

    for stats in summary.values():
        scores = stats.pop("scores")
        stats["count"] = len(scores)
        stats["average"] = round(sum(scores) / len(scores), 2) if scores else None
    return summary


def main():
    parser = argparse.ArgumentParser(description="Antworten mit Foundry Evaluations bewerten")
    parser.add_argument("answers_file", nargs="?", type=Path, help="Antwortdatei (Standard: neueste)")
    args = parser.parse_args()

    load_dotenv(PROJECT_ROOT / ".env")
    project_endpoint = os.environ["FOUNDRY_PROJECT_ENDPOINT"]
    judge_model = os.environ["FOUNDRY_MODEL_DEPLOYMENT"]

    answers_file = args.answers_file or find_latest_answers_file()
    rows = load_rows(answers_file)
    print(f"Bewerte {len(rows)} Antworten aus {answers_file.name} (Richter: {judge_model})\n")

    with AIProjectClient(endpoint=project_endpoint, credential=DefaultAzureCredential()) as project:
        with project.get_openai_client() as openai_client:
            # 1. Evaluation anlegen: Aufbau der Datenzeilen + Evaluatoren
            data_source_config = DataSourceConfigCustom(
                type="custom",
                item_schema={
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "category": {"type": "string"},
                        "query": {"type": "string"},
                        "response": {"type": "string"},
                        "context": {"type": "string"},
                        "ground_truth": {"type": "string"},
                    },
                    "required": ["query", "response", "context", "ground_truth"],
                },
            )
            evaluation = openai_client.evals.create(
                name="wildniswerk-rag-evaluation",
                data_source_config=data_source_config,
                testing_criteria=build_testing_criteria(judge_model),
            )

            # 2. Lauf starten und auf die Noten warten
            run, output_items = run_evaluation(openai_client, evaluation.id, rows, answers_file.stem)

            # 3. Fehlende Noten nachholen – nur für die betroffenen Antworten
            for attempt in range(1, MAX_RETRIES + 1):
                missing = find_missing(output_items)
                if not missing:
                    break
                print(f"\nKeine Note für {missing} – Versuch {attempt}/{MAX_RETRIES}, nur diese Antworten neu bewerten.")
                retry_rows = [row for row in rows if row["id"] in missing]
                try:
                    _, retry_items = run_evaluation(
                        openai_client, evaluation.id, retry_rows, f"{answers_file.stem}_retry{attempt}"
                    )
                except SystemExit as error:
                    # Scheitert die Wiederholung selbst, behalten wir die Noten des ersten Laufs
                    print(f"Wiederholung gescheitert: {error}")
                    break
                recovered = merge_missing(output_items, retry_items, attempt)
                print(f"Nachgeholt: {recovered or 'nichts'}")

            still_missing = find_missing(output_items)
            if still_missing:
                print(f"\nAuch nach {MAX_RETRIES} Versuchen ohne Note: {still_missing} – das Quality Gate wird rot.")

    # 4. Zusammenfassen, ausgeben und speichern
    summary = summarize(output_items)
    print("\nErgebnis (Skala 1–5, bestanden ab 3):")
    for name, stats in summary.items():
        print(
            f"  {name:<22} Ø {stats['average']}   bestanden {stats['passed']}/{stats['count']}"
            + (f"   Fehler {stats['errors']}" if stats["errors"] else "")
        )
    print(f"\nDetails im Foundry-Portal: {run.report_url}")

    scores_file = RESULTS_FOLDER / answers_file.name.replace("answers_", "scores_").replace(".jsonl", ".json")
    with open(scores_file, "w", encoding="utf-8") as file:
        json.dump(
            {"answers_file": answers_file.name, "report_url": run.report_url, "summary": summary, "items": output_items},
            file,
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    print(f"Gespeichert: {scores_file.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
