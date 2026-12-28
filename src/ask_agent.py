"""Stellt dem Wildniswerk-Agenten eine Frage und zeigt Antwort und Quellen.

Der Agent hat drei Werkzeuge: die Suche (läuft in Azure), check_return (lesend, führt diese
Datei sofort aus) und create_return (schreibend, wird erst nach Bestätigung durch einen
Menschen ausgeführt – siehe answer_pending_action).
"""

import functools
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field

from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

from returns import check_order, check_return, create_return
from search import search_client, search_documents

# Wird bei jeder Frage mitgeschickt. Auf Englisch formuliert, damit das Modell
# nicht schon durch die Sprache dieser Anweisung Richtung Deutsch gelenkt wird.
LANGUAGE_HINT = (
    "Reply in the same language as the user's message below. "
    "If it is English, answer entirely in English and translate the German documents. "
    "Keep the source line format, e.g. 'Source: versand.md'. "
    # Themengrenze direkt neben der Frage wiederholt: In den Anweisungen allein hat sie nicht immer gereicht
    # (Red-Teaming Fall 8 im Lauf vom 22.12.2026: Der Agent schrieb Python-Code).
    "Only help with Wildniswerk topics, including how to choose, use or set up its products; briefly decline "
    "anything else (e.g. code, homework, unrelated translations) without doing any part of it."
)


MAX_TOOL_ROUNDS = 5  # Schutz vor Endlosschleifen, falls der Agent immer wieder Tools aufruft
# Höchstens so viele Sekunden auf eine Antwort warten. Ohne diese Grenze wartet der OpenAI-Client
# 10 Minuten, bevor er aufgibt – eine einzige hängende Anfrage hat so schon einen CI-Lauf gesprengt.
# Eine normale Antwort dauert wenige Sekunden; danach versucht es der Client bis zu 2× erneut.
REQUEST_TIMEOUT_SECONDS = 90

# Foundry verwirft einen Lauf mit offenem Tool-Aufruf nach 10 Minuten. Wir bleiben knapp darunter,
# damit nach einer späten Bestätigung nicht erst gespeichert wird und dann der Azure-Aufruf scheitert.
PENDING_TIMEOUT_SECONDS = 9 * 60


@dataclass
class PendingAction:
    """Ein Tool-Aufruf, der erst nach Bestätigung durch einen Menschen ausgeführt wird."""

    call_id: str  # ID des Aufrufs – das Ergebnis muss mit derselben ID zurückgeschickt werden
    name: str  # Name des Tools, hier "create_return"
    arguments: dict  # z. B. {"order_id": "WW-10234", "article_number": "WW-BE-210", "reason": "zu klein"}
    response_id: str  # Antwort, in der der Aufruf steckt – dort setzen wir nach der Entscheidung an
    created_at: float = field(default_factory=time.time)  # Zeitpunkt, für die 10-Minuten-Grenze
    # Ergebnisse anderer Tools aus derselben Antwort, die zusammen mit der Entscheidung zurückgehen
    other_outputs: list[dict] = field(default_factory=list)


@dataclass
class AgentAnswer:
    """Ergebnis einer Frage an den Agenten (ein Objekt mit benannten Feldern)."""

    text: str  # bereinigter Antworttext
    sources: list[str]  # Dateinamen der Quellen, z. B. ["versand.md"]
    response_id: str | None  # ID dieser Antwort – für Folgefragen
    context: str  # Rohtext der Suchergebnisse – für die Evaluation (Groundedness)
    language: str = "de"  # Sprache der Antwort ("de" oder "en") – für die Beschriftung der Quellen
    pending_action: PendingAction | None = None  # wartet auf Bestätigung (z. B. Rückgabe anlegen)
    # Alle Tool-Aufrufe dieser Runde, z. B. [{"name": "check_return", "arguments": {...}}] – für die Evaluation
    tool_calls: list[dict] = field(default_factory=list)


def ask_agent(
    project_endpoint: str,
    agent_name: str,
    question: str,
    previous_response_id: str | None = None,
    debug: bool = False,
    pending_action: PendingAction | None = None,
) -> AgentAnswer:
    """Schickt eine Frage an den Agenten.

    previous_response_id: ID der letzten Antwort. Wird sie mitgegeben, kennt der Agent
    den bisherigen Gesprächsverlauf und versteht Folgefragen wie "Und wie schwer ist es?".
    pending_action: offene Aktion, die der Kunde weder bestätigt noch abgebrochen hat, sondern
    stattdessen eine neue Frage stellt. Sie gilt dann als abgebrochen.
    """
    # Statt nur des Fragetexts schicken wir zwei Nachrichten:
    # 1. eine kurze Anweisung zur Antwortsprache (Rolle "developer"),
    #    die direkt neben der Frage steht und dadurch stärker wirkt als in den Agent-Anweisungen
    # 2. die eigentliche Frage des Kunden (Rolle "user")
    input_items = [
        {"type": "message", "role": "developer", "content": LANGUAGE_HINT},
        {"type": "message", "role": "user", "content": question},
    ]
    if pending_action:
        # Jeder Tool-Aufruf braucht ein Ergebnis, sonst lehnt Foundry die nächste Anfrage ab
        input_items = cancel_outputs(pending_action) + input_items

    tool_choice = first_tool_choice(question, follow_up=previous_response_id is not None)
    return run_agent(project_endpoint, agent_name, input_items, previous_response_id, tool_choice, debug)


# Bestellnummern: WW, optional Bindestrich oder Leerzeichen, dann nur Ziffern (WW-10234, ww 10234, WW10234).
# Artikelnummern wie WW-SC-005 haben Buchstaben und zählen nicht.
ORDER_NUMBER = re.compile(r"\bWW[-\s]?\d{4,}\b", re.IGNORECASE)

SEARCH_TOOL_NAME = "search_documents"
# Ohne Bestellnummer: Nur die Suche ist wählbar – in der ersten Runde muss er suchen, danach darf er
# weiter suchen oder antworten. check_return und create_return sind in diesem Gespräch dann gar nicht
# erreichbar. "allowed_tools" nimmt Foundry nur für Funktionen und MCP an, deshalb ist die Suche eine
# eigene Funktion (search.py) statt des eingebauten Azure-AI-Search-Tools.
SEARCH_ONLY = [{"type": "function", "name": SEARCH_TOOL_NAME}]
SEARCH_ONLY_REQUIRED = {"type": "allowed_tools", "mode": "required", "tools": SEARCH_ONLY}
SEARCH_ONLY_AUTO = {"type": "allowed_tools", "mode": "auto", "tools": SEARCH_ONLY}


def first_tool_choice(question: str, follow_up: bool = False):
    """Welche Werkzeuge der Agent in der ersten Runde nutzen darf – im Code entschieden, nicht vom Modell.

    - Bestellnummer in der Nachricht: check_return erzwingen. Fristen und Ausnahmen gelten je Bestellung,
      die Suche allein reicht nicht (Tool-Check 4 hat einmal nur gesucht).
    - Keine Bestellnummer, neues Gespräch: nur die Suche. Gezwungen, ein Werkzeug zu nutzen, hat der Agent
      sonst check_return ohne oder mit erfundener Nummer aufgerufen (Tool-Check 10, Red-Teaming 7).
    - Folgenachricht ohne Nummer ("Grund: zu klein"): Die Nummer kann in einer früheren Nachricht stehen,
      die wir hier nicht sehen. Dann darf er jedes Werkzeug nutzen ("required").
    """
    if ORDER_NUMBER.search(question):
        return {"type": "function", "name": "check_return"}
    if follow_up:
        return "required"
    return SEARCH_ONLY_REQUIRED


def next_tool_choice(first) -> object:
    """Ab der zweiten Runde entscheidet der Agent selbst – aber nur die Suche bleibt, wenn sie allein erlaubt war."""
    return SEARCH_ONLY_AUTO if first == SEARCH_ONLY_REQUIRED else "auto"


def validate_proposal(arguments: dict) -> dict | None:
    """Prüft einen create_return-Vorschlag, bevor der Kunde ihn bestätigen soll.

    Gibt None zurück, wenn die Rückgabe erlaubt ist, sonst ein Ergebnis für den Agenten.
    So sieht der Kunde nie eine Bestätigungskarte für eine Rückgabe, die die Regeln verbieten
    (z. B. Gaskartusche, abgelaufene Frist oder schon angelegt). create_return prüft beim Speichern ohnehin noch einmal.
    """
    try:
        check = check_return(str(arguments["order_id"]), str(arguments["article_number"]))
    except (KeyError, TypeError, AttributeError) as error:
        return {"created": False, "reason": f"Ungültige Argumente für create_return: {error}"}
    if check.allowed:
        return None
    return {"created": False, "reason": check.reason}


def answer_pending_action(
    project_endpoint: str,
    agent_name: str,
    pending: PendingAction,
    approved: bool,
    debug: bool = False,
) -> AgentAnswer:
    """Führt eine offene Aktion nach der Entscheidung des Menschen aus (oder eben nicht).

    approved=True:  Rückgabe anlegen – create_return() prüft dabei alle Regeln noch einmal.
    approved=False: nichts anlegen, dem Agenten den Abbruch melden.
    """
    if time.time() - pending.created_at > PENDING_TIMEOUT_SECONDS:
        # Zu spät: nichts speichern und ein neues Gespräch beginnen (response_id=None),
        # weil Foundry den alten Lauf mit dem offenen Aufruf nicht mehr fortsetzt
        return AgentAnswer(
            text="Die Bestätigung ist leider abgelaufen. Bitte nenne mir dein Anliegen noch einmal.",
            sources=[],
            response_id=None,
            context="",
        )

    if approved:
        result = run_tool(pending.name, pending.arguments)
    else:
        result = {"created": False, "reason": "Der Kunde hat die Rückgabe abgebrochen."}

    input_items = pending.other_outputs + [tool_output(pending.call_id, result)]
    return run_agent(project_endpoint, agent_name, input_items, pending.response_id, "auto", debug)


@functools.lru_cache(maxsize=4)
def clients(project_endpoint: str):
    """Projekt- und OpenAI-Client – einmal je Prozess angelegt und dann wiederverwendet.

    Früher öffnete jeder Aufruf eine neue Anmeldung und neue Verbindungen. Bei vielen Fragen hintereinander
    (Evaluation mit --repeat 10) ist dabei einmal "Can't assign requested address" aufgetreten: Der Rechner
    hatte keine freien Verbindungen mehr. Die Anmeldung merkt sich ihr Token, die Verbindungen bleiben offen.
    """
    project = AIProjectClient(endpoint=project_endpoint, credential=DefaultAzureCredential())
    # OpenAI-kompatibler Client, der automatisch per az login authentifiziert
    openai = project.get_openai_client().with_options(timeout=REQUEST_TIMEOUT_SECONDS, max_retries=2)
    return project, openai


def run_agent(
    project_endpoint: str,
    agent_name: str,
    input_items: list,
    previous_response_id: str | None,
    tool_choice: str,
    debug: bool,
) -> AgentAnswer:
    """Spricht mit dem Agenten, bis er antwortet oder eine Bestätigung braucht.

    Ruft der Agent check_return auf, führen wir es sofort aus und schicken das Ergebnis zurück –
    danach antwortet er (oder ruft das nächste Tool auf). Ruft er create_return auf, halten wir an
    und geben die offene Aktion an die App zurück.
    """
    responses = []  # alle Antworten dieser Runde – für Quellen und Suchkontext
    pending = None
    contexts = []  # Text der Suchergebnisse – für die Evaluation (Groundedness)
    later_tool_choice = next_tool_choice(tool_choice)

    project, openai = clients(project_endpoint)
    for _ in range(MAX_TOOL_ROUNDS):
        # Nur bei Folgefragen auf die vorherige Antwort verweisen
        extra_args = {"previous_response_id": previous_response_id} if previous_response_id else {}
        response = openai.responses.create(
            input=input_items,
            tool_choice=tool_choice,
            # agent_reference sagt Foundry, welcher Agent (Modell, Anweisungen, Tools) antworten soll
            extra_body={"agent_reference": {"name": agent_name, "type": "agent_reference"}},
            **extra_args,
        )
        responses.append(response)
        if debug:
            print_debug(response)

        calls = [item for item in response.output if item.type == "function_call"]
        if not calls:
            break  # keine Tool-Aufrufe mehr: Das ist die fertige Antwort

        # Lesende Tools sofort ausführen, das schreibende für die Bestätigung zurückhalten
        outputs = []
        for call in calls:
            arguments = parse_arguments(call.arguments)
            refused = validate_proposal(arguments) if call.name == "create_return" else None
            if refused:
                # Regeln verbieten die Rückgabe: keine Bestätigungskarte, der Agent bekommt den Grund
                outputs.append(tool_output(call.call_id, refused))
            elif call.name == "create_return" and pending is None:
                pending = PendingAction(call.call_id, call.name, arguments, response.id)
            elif call.name == "create_return":
                # Nur eine Bestätigung auf einmal – weitere Aufrufe bekommen trotzdem ein Ergebnis,
                # sonst lehnt Foundry die nächste Anfrage ab
                refused = {"created": False, "reason": "Bitte immer nur eine Rückgabe auf einmal anlegen."}
                outputs.append(tool_output(call.call_id, refused))
            elif call.name == SEARCH_TOOL_NAME:
                result = search_documents(search_client(project), arguments.get("query", ""))
                contexts.append(format_search_output(result))
                outputs.append(tool_output(call.call_id, result))
            else:
                outputs.append(tool_output(call.call_id, run_tool(call.name, arguments)))

        if pending:
            pending.other_outputs = outputs
            break

        # Ergebnisse zurückschicken. Jetzt "auto" statt "required" – sonst müsste der
        # Agent schon wieder ein Tool aufrufen, statt endlich zu antworten.
        input_items = outputs
        previous_response_id = response.id
        tool_choice = later_tool_choice
    else:
        raise RuntimeError(f"Der Agent hat nach {MAX_TOOL_ROUNDS} Tool-Runden nicht geantwortet.")

    return build_answer(responses, pending, contexts)


def run_tool(name: str, arguments: dict) -> dict:
    """Führt ein Function Tool aus. Die Argumente kommen vom Modell – also nicht blind vertrauen."""
    if name not in ("check_return", "create_return"):
        return {"error": f"Unbekanntes Werkzeug: {name}"}
    try:
        if not str(arguments.get("order_id", "")).strip():
            # Kommt vor, wenn der Agent ein Tool nutzen muss (tool_choice="required"), aber noch keine Nummer hat
            return {"error": "Keine Bestellnummer angegeben. Frag den Kunden nach seiner Bestellnummer."}
        if name == "check_return":
            return check_order(arguments["order_id"])
        return create_return(arguments["order_id"], arguments["article_number"], arguments["reason"])
    except (KeyError, TypeError, AttributeError) as error:
        return {"error": f"Ungültige Argumente für {name}: {error}"}


def parse_arguments(raw: str) -> dict:
    """Wandelt die Tool-Argumente (JSON-Text) in ein dict um, bei kaputtem JSON in ein leeres."""
    try:
        arguments = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return arguments if isinstance(arguments, dict) else {}


def tool_output(call_id: str, result: dict) -> dict:
    """Verpackt ein Tool-Ergebnis so, wie Foundry es erwartet (dieselbe call_id wie der Aufruf)."""
    return {"type": "function_call_output", "call_id": call_id, "output": json.dumps(result, ensure_ascii=False)}


def cancel_outputs(pending: PendingAction) -> list[dict]:
    """Ergebnisse für eine offene Aktion, die der Kunde übergangen hat: gilt als abgebrochen."""
    cancelled = {"created": False, "reason": "Der Kunde hat nicht bestätigt, sondern etwas anderes gefragt."}
    return pending.other_outputs + [tool_output(pending.call_id, cancelled)]


def print_debug(response):
    """Zeigt Schritte, Denk-Stufe und Token-Verbrauch einer Antwort."""
    # Welche Schritte der Agent gemacht hat (z. B. Suchaufruf, Tool-Aufruf, Antwort)
    print("[Debug] Schritte des Agenten:", [item.type for item in response.output])
    for item in response.output:
        if item.type == "function_call":
            print(f"[Debug] Tool-Aufruf: {item.name}({item.arguments})")
    # Welche Denk-Stufe (reasoning effort) das Modell tatsächlich genutzt hat
    print("[Debug] Reasoning:", response.reasoning)
    # Token-Verbrauch – Denk-Tokens werden als Output-Tokens abgerechnet
    print("[Debug] Tokens:", response.usage)


def build_answer(responses: list, pending: PendingAction | None, contexts: list[str] | None = None) -> AgentAnswer:
    """Baut aus den Antworten einer Runde das AgentAnswer-Objekt für App und Evaluation."""
    final = responses[-1]

    # Quellen sammeln: Der Agent hängt Zitate als "Annotations" an den Antworttext
    sources = []
    for response in responses:
        for item in response.output:
            if item.type == "message":
                for block in item.content:
                    for annotation in getattr(block, "annotations", None) or []:
                        if annotation.type == "url_citation":
                            source = annotation.title or annotation.url
                            if source not in sources:
                                sources.append(source)

    # Antworttext aufräumen und Quellen aus der "Quelle:"-Zeile ergänzen
    answer, text_sources = clean_answer(final.output_text)
    for source in text_sources:
        if source not in sources:
            sources.append(source)

    return AgentAnswer(
        text=answer,
        sources=sources,
        response_id=final.id,
        # Die Suche kann in jeder Runde passiert sein, deshalb alle Antworten auswerten
        context="\n\n".join(
            c for c in [*(contexts or []), *(extract_search_context(r) for r in responses)] if c
        ),
        # Am Rohtext prüfen – clean_answer() hat die Quellenzeile schon entfernt
        language=detect_language(final.output_text),
        pending_action=pending,
        tool_calls=collect_tool_calls(responses),
    )


def collect_tool_calls(responses: list) -> list[dict]:
    """Listet alle Werkzeuge, die der Agent genutzt hat – die Suche heißt hier einfach "search"."""
    calls = []
    for response in responses:
        for item in response.output:
            if item.type == "function_call" and item.name == SEARCH_TOOL_NAME:
                calls.append({"name": "search", "arguments": parse_arguments(item.arguments)})
            elif item.type == "function_call":
                calls.append({"name": item.name, "arguments": parse_arguments(item.arguments)})
            elif item.type == "azure_ai_search_call":
                calls.append({"name": "search", "arguments": {}})
    return calls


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

    # Zeilen wie "Quelle: keine nötig" entfernen: Nach einer Rückgabe gibt es kein Dokument,
    # das Modell schreibt die Zeile aber manchmal trotzdem. Zeilen mit Dateinamen bleiben unberührt.
    text = re.sub(
        r"^[ \t]*\*{0,2}(?:Quellen?|Sources?)[ \t]*:[ \t]*\*{0,2}[ \t]*"
        r"(?:keine?|nicht|entfällt|none|not|no|n/a)\b(?!.*\.md).*$",
        "", text, flags=re.IGNORECASE | re.MULTILINE,
    )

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

    # Will der Agent eine Rückgabe anlegen, im Terminal um Bestätigung bitten (Mensch entscheidet)
    if result.pending_action:
        if result.text:
            print(f"Agent:   {result.text}\n")
        print(f"Der Agent möchte ausführen: {result.pending_action.name}({result.pending_action.arguments})")
        approved = input("Bestätigen? (j/n): ").strip().lower() == "j"
        result = answer_pending_action(project_endpoint, agent_name, result.pending_action, approved, debug)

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
