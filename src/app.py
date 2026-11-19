"""Streamlit-Chat-Oberfläche für den Wildniswerk-Kundenservice-Agenten.

Start (im Projektordner, venv aktiv):
    streamlit run src/app.py
"""

import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

# Streamlit nimmt den Ordner des Skripts (src/) in den Suchpfad auf,
# deshalb können wir ask_agent.py direkt importieren
from ask_agent import answer_pending_action, ask_agent
from returns import check_return

# Konfiguration aus der .env-Datei laden
load_dotenv()
PROJECT_ENDPOINT = os.environ["FOUNDRY_PROJECT_ENDPOINT"]
AGENT_NAME = os.environ["AGENT_NAME"]

GITHUB_URL = "https://github.com/minhhuyvo-dev/azure-rag-customer-support"
STYLE_FILE = Path(__file__).parent / "style.css"  # eigenes Design (Sprechblasen, Chips, …)

WELCOME_TEXT = (
    "Hallo! Ich bin der Kundenservice-Assistent von **Wildniswerk**. "
    "Ich helfe dir bei Fragen zu **Rückgabe, Versand, Garantie, Zahlung** und unseren **Produkten** – "
    "und nenne dir zu jeder Antwort die Quelle. Was möchtest du wissen?"
)

EXAMPLE_QUESTIONS = [
    "Wie lange habe ich Zeit für eine Rückgabe?",
    "Was kostet der Versand nach Österreich?",
    "Welches Zelt passt für eine Familie mit Kind?",
    "Habt ihr eine Filiale in Hamburg?",
]

# Kopfleiste im Stil eines Chat-Widgets (Logo-Kreis, Name, Status)
HEADER_HTML = """
<div class="ww-header">
  <div class="ww-logo">W</div>
  <div>
    <div class="ww-title">Wildniswerk Kundenservice</div>
    <div class="ww-subtitle">
      <span class="ww-status">Online</span> · Demo mit fiktivem Outdoor-Händler ·
      antwortet nur aus den Unternehmensdokumenten
    </div>
  </div>
</div>
"""

# Drei Punkte, die per CSS-Animation hüpfen, solange der Agent arbeitet
TYPING_HTML = '<div class="ww-typing"><span></span><span></span><span></span></div>'

# --- Seitenkopf ---
st.set_page_config(page_title="Wildniswerk Kundenservice", page_icon="🏕️")
st.html(f"<style>{STYLE_FILE.read_text(encoding='utf-8')}</style>")
st.html(HEADER_HTML)

# --- Chatverlauf im Session State speichern ---
# Streamlit führt das Skript bei jeder Eingabe komplett neu aus.
# st.session_state bleibt dabei erhalten, normale Variablen nicht.
if "messages" not in st.session_state:
    st.session_state.messages = []  # Liste von {"role", "content", "sources"}
if "last_response_id" not in st.session_state:
    # ID der letzten Agent-Antwort – damit versteht der Agent Folgefragen
    st.session_state.last_response_id = None
if "chip_question" not in st.session_state:
    st.session_state.chip_question = None  # per Klick gewählte Beispielfrage
if "pending_action" not in st.session_state:
    # Aktion, die der Agent ausführen möchte (z. B. Rückgabe anlegen) und die auf Bestätigung wartet
    st.session_state.pending_action = None
if "decision" not in st.session_state:
    st.session_state.decision = None  # True = bestätigt, False = abgebrochen, None = noch nichts geklickt


def choose_example(question: str):
    """Wird beim Klick auf einen Chip ausgeführt – noch bevor die Seite neu gezeichnet wird."""
    st.session_state.chip_question = question


def decide(approved: bool):
    """Wird beim Klick auf "Bestätigen" oder "Abbrechen" ausgeführt."""
    st.session_state.decision = approved


# --- Seitenleiste: kompakte Projektinfo für Recruiter ---
with st.sidebar:
    st.subheader("Über das Projekt")
    st.markdown(
        "Ein **RAG-Kundenservice-Assistent**: Er sucht passende Abschnitte in den "
        "Unternehmensdokumenten und antwortet nur auf dieser Grundlage – mit Quellenangabe."
    )
    # Details nur bei Bedarf aufklappen, damit die Seitenleiste nicht überladen wirkt
    with st.expander("Tech-Stack", icon=":material/build:"):
        st.markdown(
            "- Microsoft Foundry Agent (gpt-5.4-mini)\n"
            "- Azure AI Search (hybride Vektorsuche)\n"
            "- Azure Blob Storage\n"
            "- Python · Streamlit\n"
            "- Entra ID / RBAC, keine Keys im Code"
        )
    st.link_button("Code auf GitHub", GITHUB_URL, icon=":material/code:", width="stretch")

    # "Chat leeren" nur zeigen, wenn es etwas zu leeren gibt
    if st.session_state.messages:
        st.divider()
        if st.button("Chat leeren", icon=":material/delete:", width="stretch", type="tertiary"):
            st.session_state.messages = []
            st.session_state.last_response_id = None  # neues Gespräch ohne alten Verlauf
            st.session_state.pending_action = None
            st.rerun()


def bubble(role: str, name: str):
    """Leere Sprechblase für "user" (rechts) oder "assistant" (links).

    Eine Zeile über die ganze Breite richtet die Blase aus, die Blase selbst ist nur
    so breit wie ihr Text. name macht die keys eindeutig.
    """
    row = st.container(
        horizontal=True,
        horizontal_alignment="right" if role == "user" else "left",
        key=f"row-{role}-{name}",
    )
    return row.container(key=f"bubble-{role}-{name}", width="content")


def show_message(message: dict, name: str):
    """Zeigt eine Nachricht als Sprechblase, beim Assistenten die Quellen klein darunter."""
    with bubble(message["role"], name):
        st.markdown(message["content"])
    sources = message.get("sources", [])
    if sources:
        with st.container(key=f"sources-{name}"):
            label = source_label(message.get("language", "de"), len(sources))
            st.markdown(f":material/description: {label}: " + " · ".join(sources))


def source_label(language: str, count: int) -> str:
    """Beschriftung der Quellen passend zur Antwortsprache, in Ein- oder Mehrzahl."""
    if language == "en":
        return "Source" if count == 1 else "Sources"
    return "Quelle" if count == 1 else "Quellen"


def describe_cost(cost: float | None) -> str:
    """Rücksendekosten für die Karte: kostenlos, Betrag oder auf eigene Kosten."""
    if cost is None:
        return "auf eigene Kosten (kein Rücksendeetikett)"
    if cost == 0:
        return "kostenlos, mit Rücksendeetikett"
    return f"{cost:.2f} €".replace(".", ",") + " (wird von der Erstattung abgezogen)"


def show_confirmation(pending):
    """Karte mit der geplanten Rückgabe und den Buttons – hier entscheidet der Mensch.

    Die Angaben prüfen wir lokal mit check_return() nach (kostenlos, ohne Azure),
    statt dem Agenten blind zu glauben.
    """
    args = pending.arguments
    check = check_return(args.get("order_id", ""), args.get("article_number", ""))
    with bubble("assistant", "confirm"):
        st.markdown("**Rückgabe anlegen?**")
        st.markdown(
            f"- **Bestellung:** {args.get('order_id', '–')}\n"
            f"- **Artikel:** {check.article_name or args.get('article_number', '–')}\n"
            f"- **Grund:** {args.get('reason', '–')}\n"
            + (f"- **Rücksendung:** {describe_cost(check.return_cost)}" if check.allowed else "")
        )
        if not check.allowed:
            st.warning(check.reason, icon=":material/block:")
        with st.container(horizontal=True, key="confirm-buttons"):
            # Bestätigen nur, wenn die Regeln es erlauben – entschieden wird trotzdem noch einmal in returns.py
            st.button("Bestätigen", type="primary", icon=":material/check:",
                      on_click=decide, args=(True,), disabled=not check.allowed)
            st.button("Abbrechen", icon=":material/close:", on_click=decide, args=(False,))


def run_with_typing(call):
    """Zeigt hüpfende Punkte in einer Bot-Blase, solange call() läuft. Bei Fehlern: Meldung, None."""
    with bubble("assistant", "typing"):
        typing = st.empty()  # Platzhalter, der später geleert wird
        typing.html(TYPING_HTML)
        try:
            return call()
        except Exception as error:
            # Fehler freundlich anzeigen, statt die App abstürzen zu lassen
            typing.error(f"Bei der Anfrage ist ein Fehler aufgetreten: {error}")
            return None


# --- Neue Eingabe: Frage aus dem Eingabefeld, Klick auf einen Chip oder auf einen Button der Karte ---
# Das Eingabefeld steht immer unten, egal wo es im Code aufgerufen wird.
question = st.chat_input("Deine Frage an den Kundenservice …") or st.session_state.chip_question
st.session_state.chip_question = None
decision = st.session_state.decision if st.session_state.pending_action else None
st.session_state.decision = None

# Was als neue Nachricht des Kunden erscheint – die Entscheidung auf der Karte zählt auch dazu
if question:
    new_input = question
elif decision is not None:
    new_input = "Rückgabe bestätigt" if decision else "Rückgabe abgebrochen"
else:
    new_input = None

# --- Begrüßung (wird nur angezeigt, nicht gespeichert) ---
show_message({"role": "assistant", "content": WELCOME_TEXT}, "welcome")

# Feste Platzhalter für Chips und Karte: Streamlit zeigt Elemente des vorigen Durchlaufs blass
# weiter an, bis der neue fertig ist. Ohne Platzhalter würde die neue Nachricht in die alte
# Chip-Zeile bzw. Karte rutschen, solange der Agent antwortet. empty() entfernt sie sofort.

# --- Beispielfragen als Chips, nur solange der Chat leer ist ---
chips_slot = st.empty()
if st.session_state.messages or new_input:
    chips_slot.empty()
else:
    with chips_slot.container(horizontal=True, key="chips"):
        for example in EXAMPLE_QUESTIONS:
            st.button(example, on_click=choose_example, args=(example,))

# --- Bisheriger Verlauf ---
for index, message in enumerate(st.session_state.messages):
    show_message(message, str(index))

# --- Wartet eine Aktion auf Bestätigung? Dann die Karte zeigen (nur solange nichts Neues kam) ---
card_slot = st.empty()
if st.session_state.pending_action and not new_input:
    with card_slot.container():
        show_confirmation(st.session_state.pending_action)
else:
    card_slot.empty()

# --- Neue Eingabe beantworten: währenddessen hüpfende Punkte in einer Bot-Blase ---
if new_input:
    # Die neue Nachricht erscheint sofort, in den Verlauf kommt sie erst nach erfolgreicher Antwort
    show_message({"role": "user", "content": new_input}, "new")

    # Die offene Aktion wird jetzt erledigt – egal ob bestätigt, abgebrochen oder durch eine neue Frage
    pending = st.session_state.pending_action
    st.session_state.pending_action = None

    if question:
        # Mit pending_action gilt eine übergangene Karte als abgebrochen (siehe ask_agent)
        result = run_with_typing(lambda: ask_agent(
            PROJECT_ENDPOINT,
            AGENT_NAME,
            question,
            previous_response_id=st.session_state.last_response_id,
            pending_action=pending,
        ))
    else:
        result = run_with_typing(lambda: answer_pending_action(PROJECT_ENDPOINT, AGENT_NAME, pending, decision))

    if result is None:
        st.stop()  # Fehlermeldung steht schon da; die unbeantwortete Eingabe kommt nicht in den Verlauf

    st.session_state.messages.append({"role": "user", "content": new_input})
    st.session_state.last_response_id = result.response_id
    st.session_state.pending_action = result.pending_action  # neue Karte, falls der Agent etwas anlegen will
    if result.text:  # bei einer reinen Aktion ohne Begleittext keine leere Blase zeigen
        st.session_state.messages.append(
            {"role": "assistant", "content": result.text, "sources": result.sources, "language": result.language}
        )
    # Seite neu zeichnen: Die Antwort (und ggf. die Karte) erscheint, die Punkte verschwinden
    # (kein neuer Azure-Aufruf: beim Neuzeichnen gibt es keine neue Eingabe)
    st.rerun()
