"""Stellt dem Wildniswerk-Agenten eine Frage und zeigt Antwort und Quellen."""

import json
import os
import re
import sys
from dataclasses import dataclass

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


@dataclass
class AgentAnswer:
    """Ergebnis einer Frage an den Agenten (ein Objekt mit benannten Feldern)."""

    text: str  # bereinigter Antworttext
    sources: list[str]  # Dateinamen der Quellen, z. B. ["versand.md"]
    response_id: str  # ID dieser Antwort – für Folgefragen
    context: str  # Rohtext der Suchergebnisse – für die Evaluation (Groundedness)
    language: str = "de"  # Sprache der Antwort ("de" oder "en") – für die Beschriftung der Quellen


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

    Gibt ein AgentAnswer-Objekt zurück.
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
        # Welche Denk-Stufe (reasoning effort) das Modell tatsächlich genutzt hat
        print("[Debug] Reasoning:", response.reasoning)
        # Token-Verbrauch – Denk-Tokens werden als Output-Tokens abgerechnet
        print("[Debug] Tokens:", response.usage)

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

    return AgentAnswer(
        text=answer,
        sources=sources,
        response_id=response.id,
        context=extract_search_context(response),
        # Am Rohtext prüfen – clean_answer() hat die Quellenzeile schon entfernt
        language=detect_language(response.output_text),
    )


def detect_language(text: str) -> str:
    """Erkennt an der Quellenzeile, ob der Agent auf Englisch geantwortet hat.

    Bei englischen Fragen schreibt der Agent "Source: …" (siehe LANGUAGE_HINT), sonst "Quelle: …".
    Gibt "en" oder "de" zurück. Ohne Quellenzeile gilt Deutsch (Standardsprache).
    """
    return "en" if re.search(r"\bSources?\s*:", text) else "de"


def extract_search_context(response) -> str:
    """Holt den Rohtext der Suchergebnisse aus der Antwort.

    Der Agent führt vor der Antwort den Schritt "azure_ai_search_call_output" aus –
    darin stehen die gefundenen Textabschnitte. Die Evaluation (Groundedness) prüft später,
    ob die Antwort durch genau diese Abschnitte gedeckt ist.
    """
    parts = []
    for item in response.output:
        if item.type == "azure_ai_search_call_output":
            data = item.model_dump()
            parts.append(format_search_output(data.get("output", data)))
    return "\n\n".join(parts)


def format_search_output(raw) -> str:
    """Macht aus dem rohen Suchergebnis lesbaren Text: "[datei.md]" + Inhalt je Abschnitt.

    Das Suchergebnis kommt als JSON mit einer Liste "documents" (je "title" und "content").
    IDs, URLs und Scores lassen wir weg – der Richter bei der Evaluation braucht nur den Text.
    Hat das Ergebnis ein unerwartetes Format, geben wir es unverändert als Text zurück.
    """
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
        documents = data["documents"]
        return "\n\n".join(f"[{doc.get('title', '?')}]\n{doc.get('content', '').strip()}" for doc in documents)
    except (ValueError, TypeError, KeyError):
        return raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)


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
        r"\.?\*{0,2}\.?",                         # optionaler Punkt und schließende Sternchen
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
    result = ask_agent(project_endpoint, agent_name, question, debug=debug)

    # 4. Ergebnis ausgeben
    print(f"Frage:   {question}\n")
    print(f"Antwort: {result.text}\n")
    if result.sources:
        print("Quellen: " + ", ".join(result.sources))
    else:
        print("Quellen: (keine Zitate zurückgegeben)")
    if debug:
        print(f"\n[Debug] Suchergebnisse (Anfang): {result.context[:500]}")


if __name__ == "__main__":
    main()
