"""Stellt dem Wildniswerk-Agenten eine Frage und zeigt Antwort und Quellen."""

import os
import re
import sys

from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv


def ask_agent(project_endpoint: str, agent_name: str, question: str):
    """Schickt eine Frage an den Agenten und gibt (Antworttext, Quellenliste) zurück."""
    with AIProjectClient(endpoint=project_endpoint, credential=DefaultAzureCredential()) as project:
        # OpenAI-kompatibler Client, der automatisch per az login authentifiziert
        with project.get_openai_client() as openai:
            # agent_reference sagt Foundry, welcher Agent (Modell, Anweisungen, Tools) antworten soll
            response = openai.responses.create(
                input=question,
                extra_body={"agent_reference": {"name": agent_name, "type": "agent_reference"}},
            )

    # Quellen sammeln: Der Agent hängt Zitate als "Annotations" an den Antworttext
    sources = []
    for item in response.output:
        if item.type == "message":
            for block in item.content:
                for annotation in getattr(block, "annotations", None) or []:
                    if annotation.type == "url_citation":
                        source = annotation.title or annotation.url
                        if source not in sources:
                            sources.append(source)

    # Zitat-Marker wie 【5:0†source】 aus dem Text entfernen – die Quellen haben wir ja in "sources"
    answer = re.sub(r"【[^】]*】", "", response.output_text).strip()

    return answer, sources


def main():
    # 1. Konfiguration aus der .env-Datei laden
    load_dotenv()
    project_endpoint = os.environ["FOUNDRY_PROJECT_ENDPOINT"]
    agent_name = os.environ["AGENT_NAME"]

    # 2. Frage aus der Kommandozeile nehmen, sonst im Terminal nachfragen
    if len(sys.argv) > 1:
        question = sys.argv[1]
    else:
        question = input("Bitte gib deine Frage ein: ").strip()
        if not question:
            print("Keine Frage eingegeben.")
            return

    # 3. Agent fragen
    answer, sources = ask_agent(project_endpoint, agent_name, question)

    # 4. Ergebnis ausgeben
    print(f"Frage:   {question}\n")
    print(f"Antwort: {answer}\n")
    if sources:
        print("Quellen: " + ", ".join(sources))
    else:
        print("Quellen: (keine Zitate zurückgegeben)")


if __name__ == "__main__":
    main()
