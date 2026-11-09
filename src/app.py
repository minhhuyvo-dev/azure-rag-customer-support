"""Streamlit-Chat-Oberfläche für den Wildniswerk-Kundenservice-Agenten.

Start (im Projektordner, venv aktiv):
    streamlit run src/app.py
"""

import os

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

# Eigene Avatare statt der Standard-Icons
AVATARS = {"user": "🧑", "assistant": "🏕️"}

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

# --- Seitenkopf ---
st.set_page_config(page_title="Wildniswerk Kundenservice", page_icon="🏕️")
st.title("🏕️ Wildniswerk Kundenservice")
st.caption(
    "Demo-Projekt: Wildniswerk ist ein **fiktiver** Outdoor-Händler. "
    "Der Assistent antwortet nur auf Basis der Unternehmensdokumente."
)

# --- Chatverlauf im Session State speichern ---
# Streamlit führt das Skript bei jeder Eingabe komplett neu aus.
# st.session_state bleibt dabei erhalten, normale Variablen nicht.
if "messages" not in st.session_state:
    st.session_state.messages = []  # Liste von {"role", "content", "sources"}
if "last_response_id" not in st.session_state:
    # ID der letzten Agent-Antwort – damit versteht der Agent Folgefragen
    st.session_state.last_response_id = None

# --- Seitenleiste: kompakte Projektinfo für Recruiter ---
with st.sidebar:
    st.subheader("Über das Projekt")
    st.markdown(
        "Ein **RAG-Kundenservice-Assistent**: Er sucht passende Abschnitte in den "
        "Unternehmensdokumenten und antwortet nur auf dieser Grundlage – mit Quellenangabe."
    )
    # Details nur bei Bedarf aufklappen, damit die Seitenleiste nicht überladen wirkt
    with st.expander("Tech-Stack", icon="🛠️"):
        st.markdown(
            "- Microsoft Foundry Agent (gpt-5.4-mini)\n"
            "- Azure AI Search (hybride Vektorsuche)\n"
            "- Azure Blob Storage\n"
            "- Python · Streamlit\n"
            "- Entra ID / RBAC, keine Keys im Code"
        )
    st.link_button("Code auf GitHub", GITHUB_URL, icon="💻", width="stretch")

    # "Chat leeren" nur zeigen, wenn es etwas zu leeren gibt
    if st.session_state.messages:
        st.divider()
        if st.button("🗑️ Chat leeren", width="stretch", type="tertiary"):
            st.session_state.messages = []
            st.session_state.last_response_id = None  # neues Gespräch ohne alten Verlauf
            st.rerun()


def show_sources(sources: list[str]):
    """Zeigt die Quellen als grüne Badges unter der Antwort."""
    if sources:
        st.markdown(" ".join(f":green-badge[📄 {source}]" for source in sources))


def show_message(message: dict):
    """Zeigt eine Nachricht als Sprechblase, beim Assistenten mit Quellen."""
    with st.chat_message(message["role"], avatar=AVATARS[message["role"]]):
        st.markdown(message["content"])
        show_sources(message.get("sources", []))


# --- Begrüßung (wird nur angezeigt, nicht gespeichert) und bisheriger Verlauf ---
show_message({"role": "assistant", "content": WELCOME_TEXT})
for message in st.session_state.messages:
    show_message(message)

# --- Beispielfragen als 2x2-Raster, nur solange der Chat leer ist ---
clicked_question = None
if not st.session_state.messages:
    columns = st.columns(2)
    for index, example in enumerate(EXAMPLE_QUESTIONS):
        # abwechselnd linke und rechte Spalte
        with columns[index % 2]:
            if st.button(example, width="stretch"):
                clicked_question = example

# --- Neue Frage: aus dem Eingabefeld oder per Klick auf eine Beispielfrage ---
question = st.chat_input("Deine Frage an den Kundenservice …") or clicked_question

if question:
    user_message = {"role": "user", "content": question}
    st.session_state.messages.append(user_message)
    show_message(user_message)

    with st.chat_message("assistant", avatar=AVATARS["assistant"]):
        with st.spinner("Suche in den Unterlagen …"):
            try:
                result = ask_agent(
                    PROJECT_ENDPOINT,
                    AGENT_NAME,
                    question,
                    previous_response_id=st.session_state.last_response_id,
                )
                st.session_state.last_response_id = result.response_id
                answer, sources = result.text, result.sources
            except Exception as error:
                # Fehler freundlich anzeigen, statt die App abstürzen zu lassen
                st.error(f"Bei der Anfrage ist ein Fehler aufgetreten: {error}")
                st.stop()

        st.markdown(answer)
        show_sources(sources)

    st.session_state.messages.append({"role": "assistant", "content": answer, "sources": sources})
    # Seite neu zeichnen, damit die Beispielfragen verschwinden
    # (kein neuer Azure-Aufruf: beim Neuzeichnen gibt es keine neue Frage)
    st.rerun()
