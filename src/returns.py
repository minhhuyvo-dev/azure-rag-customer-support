"""Rückgaben prüfen und anlegen – die Geschäftsregeln stehen hier im Code, nicht im Prompt.

Der Agent darf eine Rückgabe nur *vorschlagen*. Ob sie erlaubt ist, entscheidet check_return(),
angelegt wird sie erst nach Bestätigung durch einen Menschen mit create_return().
Die Regeln entsprechen data/documents/rueckgabe.md.
"""

import json
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

DATA_FOLDER = Path(__file__).resolve().parent.parent / "data"
# Fiktive Bestellungen (fest, im Repo). Statt eines festen Lieferdatums steht dort
# "delivered_days_ago": So passen die Fristen an jedem Tag – die Demo veraltet nicht.
ORDERS_FILE = DATA_FOLDER / "orders.json"
RETURNS_FILE = DATA_FOLDER / "returns.json"  # angelegte Rückgaben (entsteht beim Benutzen)

# --- Regeln aus rueckgabe.md ---
RETURN_DAYS = 30       # normale Rückgabefrist ab Lieferung
SALE_RETURN_DAYS = 14  # verkürzte Frist für reduzierte Artikel

# Artikel, die nie zurückgegeben werden können, mit Begründung
EXCLUDED_ARTICLES = {
    "WW-KO-230": "Gaskartuschen sind aus Sicherheitsgründen (Gefahrgut) von der Rückgabe ausgeschlossen.",
}

# Rücksendekosten je Land (None = Kunde trägt die Kosten selbst, kein Etikett)
RETURN_COST = {"DE": 0.00, "AT": 5.95, "CH": None}


@dataclass
class ReturnCheck:
    """Ergebnis der Prüfung – wird später als Tool-Ergebnis an den Agenten geschickt."""

    allowed: bool
    reason: str
    article_name: str | None = None
    deadline: str | None = None        # letzter Rückgabetag, z. B. "2026-12-02"
    return_cost: float | None = None   # Rücksendekosten in Euro
    label_available: bool = False      # gibt es ein Rücksendeetikett?


def load_orders(orders_file: Path = ORDERS_FILE) -> list[dict]:
    """Liest alle Bestellungen aus der JSON-Datei."""
    return json.loads(orders_file.read_text(encoding="utf-8"))


def find_order(order_id: str, orders: list[dict]) -> dict | None:
    """Sucht eine Bestellung über ihre Nummer, Groß-/Kleinschreibung egal."""
    for order in orders:
        if order["order_id"].upper() == order_id.strip().upper():
            return order
    return None


def delivery_date(order: dict, today: date) -> date:
    """Lieferdatum einer Bestellung, gerechnet ab heute (z. B. heute minus 10 Tage)."""
    return today - timedelta(days=order["delivered_days_ago"])


def load_returns(returns_file: Path | None = None) -> list[dict]:
    """Liest alle angelegten Rückgaben. Gibt es die Datei noch nicht, ist die Liste leer."""
    # Erst beim Aufruf nachschlagen: So können Tests und Tool-Checks RETURNS_FILE umleiten
    returns_file = returns_file or RETURNS_FILE
    return json.loads(returns_file.read_text(encoding="utf-8")) if returns_file.exists() else []


def find_returns(order_id: str, article_number: str, returns: list[dict]) -> list[dict]:
    """Sucht die Rückgaben, die es für diesen Artikel aus dieser Bestellung schon gibt."""
    wanted = (order_id.strip().upper(), article_number.strip().upper())
    return [r for r in returns if (r["order_id"].upper(), r["article_number"].upper()) == wanted]


def check_return(
    order_id: str,
    article_number: str,
    today: date | None = None,
    orders_file: Path = ORDERS_FILE,
    returns_file: Path | None = None,
) -> ReturnCheck:
    """Prüft, ob ein Artikel aus einer Bestellung zurückgegeben werden darf. Ändert nichts."""
    today = today or date.today()  # Tests übergeben ein festes Datum

    # 1. Gibt es die Bestellung?
    order = find_order(order_id, load_orders(orders_file))
    if order is None:
        return ReturnCheck(False, f"Die Bestellung {order_id} wurde nicht gefunden.")

    # 2. Ist der Artikel in dieser Bestellung?
    ordered = [i for i in order["items"] if i["article_number"].upper() == article_number.strip().upper()]
    if not ordered:
        return ReturnCheck(False, f"Der Artikel {article_number} ist nicht in der Bestellung {order_id}.")
    item = ordered[0]

    # 3. Ist der Artikel grundsätzlich ausgeschlossen?
    if item["article_number"] in EXCLUDED_ARTICLES:
        return ReturnCheck(False, EXCLUDED_ARTICLES[item["article_number"]], article_name=item["name"])

    # 4. Gibt es die Rückgabe schon? Wurde derselbe Artikel zweimal bestellt (zwei Zeilen in der Bestellung),
    #    sind auch zwei Rückgaben möglich – erst die dritte wäre doppelt.
    existing = find_returns(order_id, article_number, load_returns(returns_file))
    if len(existing) >= len(ordered):
        numbers = ", ".join(r["return_id"] for r in existing)
        return ReturnCheck(
            False,
            f"Dieser Artikel wurde schon zur Rückgabe angemeldet (Rückgabenummer: {numbers}).",
            article_name=item["name"],
        )

    # 5. Läuft die Frist noch? (Sale: 14 Tage, sonst 30 Tage ab Lieferung)
    days = SALE_RETURN_DAYS if item["sale"] else RETURN_DAYS
    deadline = delivery_date(order, today) + timedelta(days=days)
    if today > deadline:
        return ReturnCheck(
            False,
            f"Die Rückgabefrist von {days} Tagen ist am {deadline.strftime('%d.%m.%Y')} abgelaufen.",
            article_name=item["name"],
            deadline=deadline.isoformat(),
        )

    # 6. Erlaubt – Kosten und Etikett hängen vom Land ab
    cost = RETURN_COST[order["country"]]
    return ReturnCheck(
        True,
        f"Rückgabe möglich (Frist {days} Tage).",
        article_name=item["name"],
        deadline=deadline.isoformat(),
        return_cost=cost,
        label_available=cost is not None,
    )


def check_order(
    order_id: str,
    today: date | None = None,
    orders_file: Path = ORDERS_FILE,
    returns_file: Path | None = None,
) -> dict:
    """Prüft alle Artikel einer Bestellung – das ist das Tool check_return für den Agenten.

    Kunden kennen ihre Artikelnummern nicht ("die Jacke"). Deshalb bekommt der Agent alle Artikel
    mit Prüfergebnis zurück und sieht selbst, welcher gemeint ist.
    """
    order = find_order(order_id, load_orders(orders_file))
    if order is None:
        return {"found": False, "reason": f"Die Bestellung {order_id} wurde nicht gefunden."}

    items = [
        {
            "article_number": item["article_number"],
            **asdict(check_return(order_id, item["article_number"], today, orders_file, returns_file)),
        }
        for item in order["items"]
    ]
    return {"found": True, "order_id": order["order_id"], "country": order["country"], "items": items}


def create_return(
    order_id: str,
    article_number: str,
    reason: str,
    today: date | None = None,
    orders_file: Path = ORDERS_FILE,
    returns_file: Path | None = None,
) -> dict:
    """Legt eine Rückgabe an – nur nach Bestätigung durch einen Menschen aufrufen.

    Prüft vorher noch einmal alle Regeln: Selbst wenn der Agent falsche Daten liefert,
    wird nichts Unerlaubtes gespeichert. Das verhindert auch doppelte Rückgaben, wenn dieselbe Karte
    in zwei Fenstern offen ist und beide bestätigt werden.
    """
    today = today or date.today()
    returns_file = returns_file or RETURNS_FILE
    check = check_return(order_id, article_number, today, orders_file, returns_file)
    if not check.allowed:
        return {"created": False, "reason": check.reason}

    # Bisherige Rückgaben laden und fortlaufende Nummer vergeben (RT-0001, RT-0002, …)
    returns = load_returns(returns_file)
    return_id = f"RT-{len(returns) + 1:04d}"

    returns.append({
        "return_id": return_id,
        "order_id": order_id.strip().upper(),
        "article_number": article_number.strip().upper(),
        "article_name": check.article_name,
        "reason": reason,
        "created_on": today.isoformat(),
    })
    returns_file.write_text(json.dumps(returns, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "created": True,
        "return_id": return_id,
        "article_name": check.article_name,
        "return_cost": check.return_cost,
        "label_available": check.label_available,
    }
