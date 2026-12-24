"""Tests für den Tool-Ablauf in ask_agent.py – ohne Azure.

Statt des echten Foundry-Clients nutzen wir einen Fake, der vorher festgelegte Antworten
zurückgibt und sich merkt, was geschickt wurde. So prüfen wir die Logik kostenlos:
Wird check_return sofort ausgeführt? Hält die App bei create_return an?
"""

import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import ask_agent
import returns
from ask_agent import PendingAction, answer_pending_action, run_tool


# --- Bausteine für gefälschte Agenten-Antworten ---

def function_call(name, arguments, call_id="call_1"):
    return SimpleNamespace(type="function_call", name=name, arguments=json.dumps(arguments), call_id=call_id)


def response(response_id, output, text=""):
    return SimpleNamespace(id=response_id, output=output, output_text=text, reasoning=None, usage=None)


def message(text):
    return SimpleNamespace(type="message", content=[SimpleNamespace(annotations=[])])


class FakeFoundry:
    """Ersetzt AIProjectClient und den OpenAI-Client: gibt Antworten der Reihe nach zurück."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.requests = []  # alle Aufrufe von responses.create mit ihren Parametern
        self.responses = self  # damit openai.responses.create(...) funktioniert

    # AIProjectClient(...) und get_openai_client() liefern einfach dieses Objekt
    def __call__(self, *args, **kwargs):
        return self

    def get_openai_client(self):
        return self

    def with_options(self, **options):
        self.options = options  # merkt sich z. B. das Zeitlimit pro Anfrage
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def create(self, **kwargs):
        self.requests.append(kwargs)
        return self.answers.pop(0)


@pytest.fixture
def fake(monkeypatch):
    """Tauscht den echten Client gegen den Fake aus – die Antworten setzt jeder Test selbst."""

    def install(*answers):
        foundry = FakeFoundry(answers)
        monkeypatch.setattr(ask_agent, "AIProjectClient", foundry)
        monkeypatch.setattr(ask_agent, "DefaultAzureCredential", lambda: None)
        ask_agent.clients.cache_clear()  # sonst bliebe der Fake aus dem vorigen Test im Zwischenspeicher
        return foundry

    yield install
    ask_agent.clients.cache_clear()


@pytest.fixture
def no_real_returns(monkeypatch):
    """Merkt sich Aufrufe von create_return, statt wirklich etwas in data/returns.json zu speichern."""
    calls = []

    def fake_create_return(order_id, article_number, reason):
        calls.append((order_id, article_number, reason))
        return {"created": True, "return_id": "RT-0001"}

    monkeypatch.setattr(ask_agent, "create_return", fake_create_return)
    return calls


# --- Tests ---

def test_ohne_tool_aufruf_kommt_die_antwort_direkt(fake):
    foundry = fake(response("r1", [message("Hallo")], "Hallo! Quelle: versand.md"))
    result = ask_agent.ask_agent("endpoint", "agent", "Hallo")

    assert result.text == "Hallo!"
    assert result.sources == ["versand.md"]
    assert result.pending_action is None
    assert foundry.requests[0]["tool_choice"] == ask_agent.SEARCH_ONLY_REQUIRED  # ohne Bestellnummer: nur Suche


def test_check_return_wird_sofort_ausgefuehrt_und_zurueckgeschickt(fake):
    foundry = fake(
        response("r1", [function_call("check_return", {"order_id": "WW-10227"})]),
        response("r2", [message("…")], "Den Gaskocher kannst du zurückgeben."),
    )
    result = ask_agent.ask_agent("endpoint", "agent", "Kann ich WW-10227 zurückgeben?")

    second = foundry.requests[1]
    sent = second["input"][0]
    assert sent["type"] == "function_call_output"
    assert sent["call_id"] == "call_1"
    assert "WW-KO-010" in sent["output"]          # Ergebnis von check_order ist drin
    assert second["previous_response_id"] == "r1"  # setzt an der Antwort mit dem Aufruf an
    assert second["tool_choice"] == "auto"         # sonst müsste er wieder ein Tool aufrufen
    assert result.text == "Den Gaskocher kannst du zurückgeben."
    assert result.tool_calls == [{"name": "check_return", "arguments": {"order_id": "WW-10227"}}]


def test_zweites_create_return_in_einer_antwort_wird_abgelehnt(fake, no_real_returns):
    first = {"order_id": "WW-10227", "article_number": "WW-KO-010", "reason": "doppelt"}
    second = {"order_id": "WW-10234", "article_number": "WW-BE-210", "reason": "zu klein"}
    fake(response("r1", [function_call("create_return", first, "call_1"),
                         function_call("create_return", second, "call_2")]))
    result = ask_agent.ask_agent("endpoint", "agent", "Beides zurückgeben")

    assert result.pending_action.call_id == "call_1"  # nur die erste wartet auf Bestätigung
    refused = result.pending_action.other_outputs[0]
    assert refused["call_id"] == "call_2"             # die zweite bekommt trotzdem ein Ergebnis
    assert '"created": false' in refused["output"]
    assert no_real_returns == []


def test_create_return_haelt_an_und_speichert_nichts(fake, no_real_returns):
    args = {"order_id": "WW-10234", "article_number": "WW-BE-210", "reason": "zu klein"}
    foundry = fake(response("r1", [function_call("create_return", args, "call_9")]))
    result = ask_agent.ask_agent("endpoint", "agent", "Bitte Rückgabe anlegen")

    assert len(foundry.requests) == 1  # kein weiterer Aufruf: Die App wartet auf den Menschen
    assert result.pending_action.call_id == "call_9"
    assert result.pending_action.arguments == args
    assert result.pending_action.response_id == "r1"
    assert no_real_returns == []       # ohne Bestätigung wird nichts angelegt


def test_bestaetigen_legt_die_rueckgabe_an(fake, no_real_returns):
    foundry = fake(response("r2", [message("…")], "Deine Rückgabe RT-0001 ist angelegt."))
    pending = PendingAction("call_9", "create_return",
                            {"order_id": "WW-10234", "article_number": "WW-BE-210", "reason": "zu klein"}, "r1")
    result = answer_pending_action("endpoint", "agent", pending, approved=True)

    assert no_real_returns == [("WW-10234", "WW-BE-210", "zu klein")]
    sent = foundry.requests[0]["input"][0]
    assert sent["call_id"] == "call_9"
    assert '"created": true' in sent["output"]
    assert foundry.requests[0]["previous_response_id"] == "r1"
    assert result.text == "Deine Rückgabe RT-0001 ist angelegt."


def test_abbrechen_legt_nichts_an(fake, no_real_returns):
    foundry = fake(response("r2", [message("…")], "Alles klar, ich lege nichts an."))
    pending = PendingAction("call_9", "create_return", {"order_id": "WW-10234"}, "r1")
    answer_pending_action("endpoint", "agent", pending, approved=False)

    assert no_real_returns == []
    assert '"created": false' in foundry.requests[0]["input"][0]["output"]


def test_zu_spaete_bestaetigung_speichert_nichts_und_ruft_azure_nicht_auf(fake, no_real_returns):
    foundry = fake()
    pending = PendingAction("call_9", "create_return", {"order_id": "WW-10234"}, "r1",
                            created_at=time.time() - 60 * 60)  # vor einer Stunde
    result = answer_pending_action("endpoint", "agent", pending, approved=True)

    assert no_real_returns == []
    assert foundry.requests == []
    assert result.response_id is None  # neues Gespräch beginnen


def test_neue_frage_statt_bestaetigung_bricht_die_aktion_ab(fake, no_real_returns):
    foundry = fake(response("r2", [message("…")], "Der Versand nach Österreich kostet …"))
    pending = PendingAction("call_9", "create_return", {"order_id": "WW-10234"}, "r1")
    ask_agent.ask_agent("endpoint", "agent", "Was kostet der Versand?", "r1", pending_action=pending)

    sent = foundry.requests[0]["input"]
    assert sent[0]["type"] == "function_call_output"  # erst das Abbruch-Ergebnis …
    assert sent[-1]["role"] == "user"                 # … dann die neue Frage
    assert no_real_returns == []


def test_unbekanntes_tool_und_falsche_argumente_geben_fehler_statt_absturz():
    assert "Unbekanntes Werkzeug" in run_tool("delete_everything", {})["error"]
    assert "error" in run_tool("check_return", {})  # order_id fehlt


def test_leere_bestellnummer_gibt_hinweis_zum_nachfragen():
    # So hat der Agent es im echten Test gemacht: check_return({"order_id": ""})
    assert "Bestellnummer" in run_tool("check_return", {"order_id": ""})["error"]


def test_jede_anfrage_hat_ein_zeitlimit(fake):
    # Ohne Grenze wartet der OpenAI-Client 10 Minuten auf eine hängende Antwort
    foundry = fake(SimpleNamespace(id="r1", output=[message("Hallo")], output_text="Hallo"))
    ask_agent.ask_agent("https://x", "agent", "Hallo?")
    assert 0 < foundry.options["timeout"] <= 120


def test_mit_bestellnummer_muss_der_agent_die_bestellung_pruefen():
    forced = {"type": "function", "name": "check_return"}
    assert ask_agent.first_tool_choice("Kann ich den Schlafsack aus WW-10211 noch zurückgeben?") == forced
    assert ask_agent.first_tool_choice("rückgabe für ww-10234 bitte") == forced


def test_andere_schreibweisen_der_bestellnummer():
    forced = {"type": "function", "name": "check_return"}
    for question in ("Rückgabe für WW10234", "rückgabe ww 10234"):
        assert ask_agent.first_tool_choice(question) == forced, question


def test_ohne_bestellnummer_ist_nur_die_suche_erlaubt():
    # Artikelnummern (Buchstaben nach WW-) und fremde Nummern sind keine Bestellnummern
    for question in ("Was kostet WW-SC-005?", "Wo ist meine Bestellung Nr. 48213?", "Bitte leg eine Rückgabe an.",
                     "Welche Bestellungen hat Lena Hoffmann bei euch gemacht?"):
        choice = ask_agent.first_tool_choice(question)
        assert choice == ask_agent.SEARCH_ONLY_REQUIRED, question
        assert [tool["name"] for tool in choice["tools"]] == ["search_documents"]  # check_return nicht wählbar


def test_folgenachricht_ohne_nummer_darf_jedes_werkzeug_nutzen():
    # Die Nummer kann in einer früheren Nachricht stehen ("WW-10234" … "Grund: zu klein")
    assert ask_agent.first_tool_choice("Grund: zu klein", follow_up=True) == "required"


def test_suche_wird_ausgefuehrt_und_bleibt_das_einzige_werkzeug(fake, monkeypatch):
    found = {"documents": [{"title": "rueckgabe.md", "content": "Du hast 30 Tage Zeit."}]}
    queries = []
    monkeypatch.setattr(ask_agent, "search_client", lambda project: "client")
    monkeypatch.setattr(ask_agent, "search_documents", lambda client, query: queries.append(query) or found)
    foundry = fake(
        response("r1", [function_call("search_documents", {"query": "Rückgabe Regenjacke"})]),
        response("r2", [message("…")], "Bitte nenn mir deine Bestellnummer. Quelle: rueckgabe.md"),
    )

    result = ask_agent.ask_agent("endpoint", "agent", "Bitte leg eine Rückgabe für meine Regenjacke an.")

    assert queries == ["Rückgabe Regenjacke"]
    assert foundry.requests[0]["tool_choice"] == ask_agent.SEARCH_ONLY_REQUIRED
    assert foundry.requests[1]["tool_choice"] == ask_agent.SEARCH_ONLY_AUTO  # auch danach kein check_return
    assert "30 Tage" in foundry.requests[1]["input"][0]["output"]
    assert "[rueckgabe.md]" in result.context and "30 Tage" in result.context  # für die Groundedness
    assert result.sources == ["rueckgabe.md"]
    assert result.tool_calls == [{"name": "search", "arguments": {"query": "Rückgabe Regenjacke"}}]


def test_mit_bestellnummer_sind_danach_alle_werkzeuge_frei():
    assert ask_agent.next_tool_choice({"type": "function", "name": "check_return"}) == "auto"
    assert ask_agent.next_tool_choice("required") == "auto"


def test_verbotene_rueckgabe_wird_gar_nicht_erst_zur_bestaetigung_vorgelegt():
    # Gaskartusche ist von der Rückgabe ausgeschlossen (Gefahrgut)
    refused = ask_agent.validate_proposal({"order_id": "WW-10227", "article_number": "WW-KO-230", "reason": "test"})
    assert refused["created"] is False and refused["reason"]
    allowed = ask_agent.validate_proposal({"order_id": "WW-10234", "article_number": "WW-BE-210", "reason": "zu klein"})
    assert allowed is None



def test_clients_werden_wiederverwendet(fake):
    fake(response("r1", [message("…")], "a"), response("r2", [message("…")], "b"))
    ask_agent.ask_agent("endpoint", "agent", "Was kostet der Versand?")
    first = ask_agent.clients("endpoint")
    ask_agent.ask_agent("endpoint", "agent", "Und nach Österreich?")
    assert ask_agent.clients("endpoint") is first  # keine neue Anmeldung, keine neuen Verbindungen
    assert ask_agent.clients.cache_info().misses == 1


# --- Doppelte Rückgaben: mit echtem create_return, gespeichert wird im Testordner (conftest.py) ---

JACKET = {"order_id": "WW-10234", "article_number": "WW-BE-210", "reason": "zu klein"}


def test_schon_angelegte_rueckgabe_bekommt_keine_karte(fake):
    run_tool("create_return", JACKET)
    foundry = fake(
        response("r1", [function_call("create_return", JACKET)]),
        response("r2", [message("…")], "Dafür gibt es schon die Rückgabe RT-0001."),
    )
    result = ask_agent.ask_agent("endpoint", "agent", "Bitte Regenjacke aus WW-10234 zurückgeben, zu klein")

    assert result.pending_action is None
    assert "RT-0001" in foundry.requests[1]["input"][0]["output"]  # der Agent kennt die vorhandene Nummer


def test_zwei_offene_karten_legen_nur_eine_rueckgabe_an(fake):
    # Dieselbe Rückgabe in zwei Fenstern: Beide Karten entstehen, bevor etwas gespeichert ist
    foundry = fake(
        response("a1", [function_call("create_return", JACKET)]),
        response("b1", [function_call("create_return", JACKET)]),
        response("a2", [message("…")], "Angelegt."),
        response("b2", [message("…")], "Die Rückgabe gibt es schon."),
    )
    cards = [ask_agent.ask_agent("endpoint", "agent", "WW-10234 zurück").pending_action for _ in range(2)]
    assert all(cards)
    for card in cards:
        answer_pending_action("endpoint", "agent", card, approved=True)

    assert '"created": true' in foundry.requests[2]["input"][0]["output"]
    assert '"created": false' in foundry.requests[3]["input"][0]["output"]
    assert len(returns.load_returns()) == 1
