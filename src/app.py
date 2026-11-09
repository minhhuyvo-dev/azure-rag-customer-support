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
from ask_agent import ask_agent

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


def choose_example(question: str):
    """Wird beim Klick auf einen Chip ausgeführt – noch bevor die Seite neu gezeichnet wird."""
    st.session_state.chip_question = question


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


# --- Neue Frage: aus dem Eingabefeld oder per Klick auf einen Chip ---
# Das Eingabefeld steht immer unten, egal wo es im Code aufgerufen wird. Wir lesen die Frage
# schon hier, damit sie sofort im Verlauf erscheint und die Chips verschwinden.
question = st.chat_input("Deine Frage an den Kundenservice …") or st.session_state.chip_question
st.session_state.chip_question = None
if question:
    st.session_state.messages.append({"role": "user", "content": question})

# --- Begrüßung (wird nur angezeigt, nicht gespeichert) ---
show_message({"role": "assistant", "content": WELCOME_TEXT}, "welcome")

# --- Beispielfragen als Chips, nur solange der Chat leer ist ---
# Fester Platzhalter: Streamlit zeigt Elemente des vorigen Durchlaufs blass weiter an, bis der
# neue fertig ist. Ohne Platzhalter würde die erste Nachricht in die alte Chip-Zeile rutschen,
# solange der Agent antwortet. empty() entfernt die Chips sofort.
chips_slot = st.empty()
if st.session_state.messages:
    chips_slot.empty()
else:
    with chips_slot.container(horizontal=True, key="chips"):
        for example in EXAMPLE_QUESTIONS:
            st.button(example, on_click=choose_example, args=(example,))

# --- Bisheriger Verlauf ---
for index, message in enumerate(st.session_state.messages):
    show_message(message, str(index))

# --- Antwort holen: währenddessen hüpfende Punkte in einer Bot-Blase ---
if question:
    with bubble("assistant", "typing"):
        typing = st.empty()  # Platzhalter, der später geleert wird
        typing.html(TYPING_HTML)
        try:
            result = ask_agent(
                PROJECT_ENDPOINT,
                AGENT_NAME,
                question,
                previous_response_id=st.session_state.last_response_id,
            )
        except Exception as error:
            # Fehler freundlich anzeigen, statt die App abstürzen zu lassen
            typing.error(f"Bei der Anfrage ist ein Fehler aufgetreten: {error}")
            st.session_state.messages.pop()  # unbeantwortete Frage nicht im Verlauf lassen
            st.stop()

    st.session_state.last_response_id = result.response_id
    st.session_state.messages.append(
        {"role": "assistant", "content": result.text, "sources": result.sources, "language": result.language}
    )
    # Seite neu zeichnen: Die Antwort erscheint aus dem Verlauf, die Punkte verschwinden
    # (kein neuer Azure-Aufruf: beim Neuzeichnen gibt es keine neue Frage)
    st.rerun()
