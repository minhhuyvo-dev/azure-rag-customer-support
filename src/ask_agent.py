"""Stellt dem Wildniswerk-Agenten eine Frage und zeigt Antwort und Quellen."""

import os
import re
import sys

from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

# Wird bei jeder Frage mitgeschickt. Auf Englisch formuliert, damit das Modell
# nicht schon durch die Sprache dieser Anweisung Richtung Deutsch gelenkt wird.
LANGUAGE_HINT = (
    "Reply in the same language as the user's message below. "
    "If it is English, answer entirely in English and translate the German documents. "
    "Keep the source line format, e.g. 'Source: versand.md'."
)


def ask_agent(
    project_endpoint: str,
    agent_name: str,
    question: str,
    previous_response_id: str | None = None,
    debug: bool = False,
):
    """Schickt eine Frage an den Agenten.

    previous_response_id: ID der letzten Antwort. Wird sie mitgegeben, kennt der Agent
    den bisherigen Gesprächsverlauf und versteht Folgefragen wie "Und wie schwer ist es?".

    Gibt (Antworttext, Quellenliste, ID dieser Antwort) zurück.
    """
    # Nur bei Folgefragen auf die vorherige Antwort verweisen
    extra_args = {}
    if previous_response_id:
        extra_args["previous_response_id"] = previous_response_id

    with AIProjectClient(endpoint=project_endpoint, credential=DefaultAzureCredential()) as project:
        # OpenAI-kompatibler Client, der automatisch per az login authentifiziert
        with project.get_openai_client() as openai:
            # agent_reference sagt Foundry, welcher Agent (Modell, Anweisungen, Tools) antworten soll
            response = openai.responses.create(
                # Statt nur des Fragetexts schicken wir zwei Nachrichten:
                # 1. eine kurze Anweisung zur Antwortsprache (Rolle "developer"),
                #    die direkt neben der Frage steht und dadurch stärker wirkt als in den Agent-Anweisungen
                # 2. die eigentliche Frage des Kunden (Rolle "user")
                input=[
                    {"type": "message", "role": "developer", "content": LANGUAGE_HINT},
                    {"type": "message", "role": "user", "content": question},
                ],
                # "required" zwingt den Agenten, bei jeder Frage das Such-Tool zu nutzen.
                # Ohne das ("auto") entscheidet das Modell selbst – und hat schon ohne Suche geantwortet.
                tool_choice="required",
                extra_body={"agent_reference": {"name": agent_name, "type": "agent_reference"}},
                **extra_args,
            )

    if debug:
        # Zeigt, welche Schritte der Agent gemacht hat (z. B. Suchaufruf, dann Antwort)
        print("[Debug] Schritte des Agenten:", [item.type for item in response.output])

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

    # Antworttext aufräumen und Quellen aus der "Quelle:"-Zeile ergänzen
    answer, text_sources = clean_answer(response.output_text)
    for source in text_sources:
        if source not in sources:
            sources.append(source)

    return answer, sources, response.id


def clean_answer(text: str):
    """Entfernt Zitat-Marker und die "Quelle:"-Zeile aus dem Text.

    Gibt (bereinigter Text, Liste der Dateinamen aus der Quelle-Zeile) zurück.
    So steht die Quelle nicht doppelt da (Text + Badge), geht aber auch nicht
    verloren, wenn das Modell keine Zitate (Annotations) mitliefert.
    """
    # Zitat-Marker wie 【5:0†source】 entfernen
    text = re.sub(r"【[^】]*】", "", text)

    # "Quelle: a.md, b.md" finden – egal ob in eigener Zeile oder am Satzende,
    # auch fett geschrieben ("**Quelle:** a.md"), mit "und"/"and" verbunden
    # oder auf Englisch ("Source: a.md"), wenn der Kunde Englisch schreibt
    source_pattern = re.compile(
        r"\*{0,2}(?:Quellen?|Sources?)\s*:\s*\*{0,2}\s*"  # "Quelle:" / "**Quellen:**" / "Source:"
        r"([\w-]+\.md(?:\s*(?:,|und|and|&)\s*[\w-]+\.md)*)"  # ein oder mehrere Dateinamen
        r"\.?",                                   # optionaler Punkt am Ende
        re.IGNORECASE,
    )

    sources = []
    for match in source_pattern.finditer(text):
        sources.extend(re.findall(r"[\w-]+\.md", match.group(1)))
    text = source_pattern.sub("", text)

    return text.strip(), sources


def main():
    # 1. Konfiguration aus der .env-Datei laden
    load_dotenv()
    project_endpoint = os.environ["FOUNDRY_PROJECT_ENDPOINT"]
    agent_name = os.environ["AGENT_NAME"]

    # Mit "--debug" werden die einzelnen Schritte des Agenten angezeigt
    args = sys.argv[1:]
    debug = "--debug" in args
    if debug:
        args.remove("--debug")

    # 2. Frage aus der Kommandozeile nehmen, sonst im Terminal nachfragen
    if args:
        question = args[0]
    else:
        question = input("Bitte gib deine Frage ein: ").strip()
        if not question:
            print("Keine Frage eingegeben.")
            return

    # 3. Agent fragen
    answer, sources, _ = ask_agent(project_endpoint, agent_name, question, debug=debug)

    # 4. Ergebnis ausgeben
    print(f"Frage:   {question}\n")
    print(f"Antwort: {answer}\n")
    if sources:
        print("Quellen: " + ", ".join(sources))
    else:
        print("Quellen: (keine Zitate zurückgegeben)")


if __name__ == "__main__":
    main()
