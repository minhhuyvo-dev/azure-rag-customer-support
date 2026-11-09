"""Bewertet die gesammelten Antworten mit Foundry Evaluations.

Ablauf:
1. Antwortdatei aus run_questions.py einlesen (standardmäßig die neueste)
2. Evaluation in Foundry anlegen: welche Felder es gibt und welche Evaluatoren bewerten
3. Lauf starten – ein Richter-Modell bewertet jede Antwort mit 1–5 Punkten
4. Auf das Ergebnis warten, Durchschnitte ausgeben und alles als JSON speichern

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


def wait_for_run(openai_client, eval_id: str, run_id: str):
    """Fragt alle 10 Sekunden nach, bis der Lauf fertig ist."""
    while True:
        run = openai_client.evals.runs.retrieve(run_id=run_id, eval_id=eval_id)
        if run.status in ("completed", "failed", "canceled"):
            return run
        print(f"  Status: {run.status} …")
        time.sleep(10)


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

            # 2. Lauf starten – die Daten schicken wir direkt mit (inline),
            #    so bleiben in Foundry keine hochgeladenen Datasets zum Aufräumen zurück
            run = openai_client.evals.runs.create(
                eval_id=evaluation.id,
                name=answers_file.stem,
                data_source=CreateEvalJSONLRunDataSourceParam(
                    type="jsonl",
                    source=SourceFileContent(
                        type="file_content",
                        content=[SourceFileContentContent(item=row) for row in rows],
                    ),
                ),
            )
            print(f"Lauf gestartet (ID {run.id}), das dauert einige Minuten.")

            # 3. Warten und Ergebnisse je Antwort abholen
            run = wait_for_run(openai_client, evaluation.id, run.id)
            print(f"\nStatus: {run.status}")
            if run.status != "completed":
                raise SystemExit(f"Lauf nicht erfolgreich: {run.model_dump().get('error')}")

            output_items = [
                item.model_dump()
                for item in openai_client.evals.runs.output_items.list(run_id=run.id, eval_id=evaluation.id)
            ]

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
