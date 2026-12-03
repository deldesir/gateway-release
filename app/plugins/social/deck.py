"""The Social Code deck on WhatsApp: the books' keyed exercises as cards, and no model.

The cards are the course's own data. The course repository writes one JSON file per book
(`bookshelf items books/<book> --fresh`: the book's items, and the fresh cases its owner kept)
into data/social-code/items/, which this repository does not track. A card is sent; the reply
is checked against the exercise's named answers; the book's key comes back. Nothing here calls
a model, writes a scene or grades in words of its own: every line a person reads is a book's,
or one of the fixed strings below.

The rules are the printed deck's. Play only the modules you have read (`module 2` opens the
cards up to Module 2). A card you miss comes back. A card right three times in a row goes in
the box. Say cards, and the exercises whose key is a reading rather than one named answer,
show the book's line whatever the reply, and count as played.
"""

import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Optional

from app.plugins import register_tool

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.getenv("SOCIAL_CODE_ITEMS_DIR")
                or Path(__file__).resolve().parents[3] / "data" / "social-code" / "items")
BOX_AT = 3                                    # right this many times in a row: in the box
KIND = {"judge": "Two seconds", "find": "Two seconds", "say": "Say it"}
HEAVY_RE = re.compile(r"\bhealth worker\b", re.I)   # the heavy case: the key is the floor's steps
KEY_POINTER_RE = re.compile(r"[^.]*\b(?:key is in|the key has|at the back)\b[^.]*\.\s*", re.I)
SHOW = {"show", "pass", "skip it", "i don t know", "dont know", "don t know"}
# RiveBot's shared substitutions turn a lone m, t, n or w into mwen, te, nou, ou before the brain sees the
# line, so the reply "M" (Mirror) or "T" (Thing) arrives as a word: read it back as the letter.
UNSUB = {"mwen": "m", "te": "t", "nou": "n", "ou": "w"}

HELP = (
    "*The Social Code: the deck*\n"
    "The books' exercises as cards, one at a time. You answer; you get the book's key.\n\n"
    "Pick a book: *small talk*, *empathy*, *deep talk*, *story*, *wit*\n"
    "*next*: a card\n"
    "*module 2*: open the cards up to Module 2\n"
    "*show*: the book's answer, when you are stuck\n"
    "*score*: what is in the box\n\n"
    "Play only the modules you have read. The count in your log is still the score that matters."
)
NO_ITEMS = "The deck has no cards on this server yet. They come from the course's books."


# ── The cards ─────────────────────────────────────────────────────────────────────

_LOCK = threading.Lock()
_CACHE: dict = {"key": None, "books": {}}


def load_books(data_dir: Optional[Path] = None) -> dict[str, list[dict]]:
    """{book name: cards in deck order}: each exercise's own items, then its fresh cases. Read
    again whenever a file changes, so a refreshed file needs no restart. Items that lean on a
    story told in their chapter stay in the book."""
    d = Path(data_dir or DATA_DIR)
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    key = (str(d), tuple((f.name, f.stat().st_mtime_ns) for f in files))
    with _LOCK:
        if _CACHE["key"] == key:
            return _CACHE["books"]
        books = {}
        for f in files:
            try:
                rows = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                logger.warning("[deck] %s unreadable: %s", f.name, e)
                continue
            rows = [r for r in rows if isinstance(r, dict) and r.get("id") and r.get("text") is not None
                    and not r.get("needs_book")]
            rows.sort(key=lambda r: (int(r.get("module", 0)), str(r.get("exercise", "")), bool(r.get("fresh"))))
            if rows:
                books[f.stem] = rows
        _CACHE.update(key=key, books=books)
        return books


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (s or "").lower()).split())


def find_book(name: str, books: dict) -> Optional[str]:
    """A book by its folder name, its title, or the title's first word ("empathy", "wit")."""
    n = _norm(name)
    for stem, cards in books.items():
        title = _norm(cards[0].get("book_title", ""))
        if n and n in (_norm(stem), title, title.split()[0] if title else "", _norm(stem.split("-")[0])):
            return stem
    return None


def match_choice(reply: str, choices: list[str]) -> Optional[str]:
    """The named answer the reply gives: the whole answer, or the start of only one of them."""
    r = _norm(reply)
    r = UNSUB.get(r, r)
    if not r:
        return None
    exact = [c for c in choices if _norm(c) == r]
    if exact:
        return exact[0]
    starts = [c for c in choices if _norm(c).startswith(r)]
    return starts[0] if len(starts) == 1 else None


def _wa(md: str) -> str:
    """The books' light Markdown in WhatsApp's: **bold** → *bold*, *italic* → _italic_."""
    s = re.sub(r"\*\*(.+?)\*\*", "\x00\\1\x00", md or "")
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"_\1_", s)
    return s.replace("\x00", "*")


def _named(card: dict) -> bool:
    return card.get("kind") == "judge" and bool(card.get("choices"))


def front(card: dict) -> str:
    new = " · new case" if card.get("fresh") else ""
    task = KEY_POINTER_RE.sub("", card.get("instruction", "")).strip()
    lines = [f"*{card['book_title']} · Module {card['module']}* · {KIND.get(card.get('kind'), 'Two seconds')}",
             f"*{_wa(card['exercise_title'])}*{new}", _wa(task), "", _wa(card["text"]), ""]
    if _named(card):
        lines.append("Reply: " + " / ".join(card["choices"]))
    elif card.get("kind") == "say":
        lines.append("Say your own line aloud, or write it here. Any reply shows the book's.")
    else:
        lines.append("Write yours and send it. Any reply shows the book's.")
    return "\n".join(lines)


def back(card: dict, verdict: str) -> str:
    """The book's side of the card. `verdict`: right, wrong or shown."""
    answer, key, note = card.get("answer", ""), card.get("key", ""), card.get("note", "")
    if key and answer and re.fullmatch(rf"\*?{re.escape(answer)}\*?[.]?", key.strip()):
        key = ""                                     # the key is the answer alone
    if card.get("kind") == "say":
        head = "*The book's steps. Keep every one.*" if HEAVY_RE.search(card.get("key", "")) else \
               "*The book's line. Yours may be better.*"
    elif verdict == "right":
        head = f"*Right: {_wa(answer)}.*"
    elif answer:
        head = f"*The book: {_wa(answer)}.*"
    else:
        head = "*The book:*"
    return "\n".join([head] + [_wa(x) for x in (key, note) if x])


# ── Who has played what ───────────────────────────────────────────────────────────

_SCHEMA = """
CREATE TABLE IF NOT EXISTS social_deck_progress (
    user_urn TEXT NOT NULL,
    item_id TEXT NOT NULL,
    seen INTEGER NOT NULL DEFAULT 0,
    streak INTEGER NOT NULL DEFAULT 0,
    missed INTEGER NOT NULL DEFAULT 0,
    last_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_urn, item_id)
);
CREATE TABLE IF NOT EXISTS social_deck_session (
    user_urn TEXT PRIMARY KEY,
    book TEXT NOT NULL,
    module INTEGER NOT NULL,
    current_item TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


class MemoryStore:
    """The store's interface, kept in memory (tests, and a gateway with no database)."""

    def __init__(self):
        self.sessions: dict[str, dict] = {}
        self.rows: dict[tuple[str, str], dict] = {}

    def session(self, urn: str) -> Optional[dict]:
        return self.sessions.get(urn)

    def save_session(self, urn: str, book: str, module: int, current: Optional[str]) -> None:
        self.sessions[urn] = {"book": book, "module": module, "current_item": current}

    def progress(self, urn: str, book: str) -> dict[str, dict]:
        return {i: dict(r) for (u, i), r in self.rows.items() if u == urn and i.startswith(f"{book}:")}

    def record(self, urn: str, item_id: str, verdict: str) -> dict:
        r = self.rows.setdefault((urn, item_id), {"seen": 0, "streak": 0, "missed": 0})
        _apply(r, verdict)
        return dict(r)


class PgStore:
    """The same, in the gateway's database (POSTGRES_URI), beside the coach's older tables."""

    def __init__(self):
        self._ready = False

    def _run(self, sql: str, params: tuple, fetch: bool = False):
        from app.plugins.social.mastery import _get_sync_conn
        conn = _get_sync_conn()
        try:
            with conn.cursor() as cur:
                if not self._ready:
                    cur.execute(_SCHEMA)
                    self._ready = True
                cur.execute(sql, params)
                rows = cur.fetchall() if fetch else None
            conn.commit()
            return rows
        finally:
            conn.close()

    def session(self, urn):
        rows = self._run("SELECT book, module, current_item FROM social_deck_session WHERE user_urn = %s", (urn,), True)
        return {"book": rows[0][0], "module": rows[0][1], "current_item": rows[0][2]} if rows else None

    def save_session(self, urn, book, module, current):
        self._run("INSERT INTO social_deck_session (user_urn, book, module, current_item) VALUES (%s, %s, %s, %s) "
                  "ON CONFLICT (user_urn) DO UPDATE SET book = EXCLUDED.book, module = EXCLUDED.module, "
                  "current_item = EXCLUDED.current_item, updated_at = now()", (urn, book, module, current))

    def progress(self, urn, book):
        rows = self._run("SELECT item_id, seen, streak, missed FROM social_deck_progress "
                         "WHERE user_urn = %s AND item_id LIKE %s", (urn, f"{book}:%"), True)
        return {i: {"seen": s, "streak": k, "missed": m} for i, s, k, m in rows}

    def record(self, urn, item_id, verdict):
        r = self.progress(urn, item_id.split(":", 1)[0]).get(item_id, {"seen": 0, "streak": 0, "missed": 0})
        _apply(r, verdict)
        self._run("INSERT INTO social_deck_progress (user_urn, item_id, seen, streak, missed) VALUES (%s, %s, %s, %s, %s) "
                  "ON CONFLICT (user_urn, item_id) DO UPDATE SET seen = EXCLUDED.seen, streak = EXCLUDED.streak, "
                  "missed = EXCLUDED.missed, last_at = now()", (urn, item_id, r["seen"], r["streak"], r["missed"]))
        return r


def _apply(r: dict, verdict: str) -> None:
    r["seen"] += 1
    if verdict == "wrong":
        r["streak"], r["missed"] = 0, r["missed"] + 1
    else:
        r["streak"] += 1


STORE = None


def _store():
    global STORE
    if STORE is None:
        STORE = PgStore()
    return STORE


# ── The game ──────────────────────────────────────────────────────────────────────

def _urn(args: dict) -> str:
    urn = (args or {}).get("user_id") or ""
    if not urn:
        try:
            from app.hermes.engine import _current_urn
            urn = _current_urn.get() or ""
        except Exception:
            urn = ""
    return urn or "anonymous"


def _first_module(cards: list[dict]) -> int:
    return min(int(c["module"]) for c in cards)


def pick(cards: list[dict], module: int, progress: dict, current: Optional[str]) -> Optional[dict]:
    """The next card: up to the open module, not in the box, not the one just played; the least
    played first, then the book's order. A missed card has its streak back at nought, so it
    comes round again."""
    open_ = [c for c in cards if int(c["module"]) <= module and progress.get(c["id"], {}).get("streak", 0) < BOX_AT]
    pool = [c for c in open_ if c["id"] != current] or open_
    if not pool:
        return None
    order = {c["id"]: n for n, c in enumerate(cards)}
    return min(pool, key=lambda c: (progress.get(c["id"], {}).get("seen", 0), order[c["id"]]))


def _deal(urn: str, book: str, module: int, cards: list[dict], lead: str = "", current: Optional[str] = None) -> str:
    """Deal the next card; `current`, a card still waiting for its answer, is skipped."""
    store = _store()
    card = pick(cards, module, store.progress(urn, book), current)
    if card is None:
        store.save_session(urn, book, module, None)
        last = max(int(c["module"]) for c in cards)
        title = cards[0]["book_title"]
        if module < last:
            return (lead + f"Every card of {title} up to Module {module} is in the box. "
                    f"When you have read the next module: *module {module + 1}*.")
        return lead + f"Every card of {title} is in the box. The rooms are the real test now."
    store.save_session(urn, book, module, card["id"])
    return lead + front(card)


def deck_help(args: dict = None, **kw) -> str:
    return HELP


def deck_book(args: dict = None, **kw) -> str:
    args = args or {}
    books = load_books()
    if not books:
        return NO_ITEMS
    stem = find_book(str(args.get("book", "")), books)
    if stem is None:
        return "Which book? *small talk*, *empathy*, *deep talk*, *story* or *wit*."
    cards = books[stem]
    module = _first_module(cards)
    return _deal(_urn(args), stem, module, cards,
                 lead=f"*{cards[0]['book_title']}*: the cards of Module {module} are open.\n\n")


def deck_module(args: dict = None, **kw) -> str:
    args = args or {}
    books, urn = load_books(), _urn(args)
    if not books:
        return NO_ITEMS
    s = _store().session(urn)
    if not s or s["book"] not in books:
        return "Pick a book first: *small talk*, *empathy*, *deep talk*, *story* or *wit*."
    cards = books[s["book"]]
    first, last = _first_module(cards), max(int(c["module"]) for c in cards)
    try:
        n = int(re.sub(r"\D", "", str(args.get("module", ""))) or 0)
    except ValueError:
        n = 0
    if not first <= n <= last:
        return f"{cards[0]['book_title']} has cards in Modules {first} to {last}. Send *module {first}* to *module {last}*."
    return _deal(urn, s["book"], n, cards, lead=f"Cards open up to Module {n}.\n\n")


def deck_card(args: dict = None, **kw) -> str:
    args = args or {}
    books, urn = load_books(), _urn(args)
    if not books:
        return NO_ITEMS
    s = _store().session(urn)
    if not s or s["book"] not in books:
        stem = "small-talk" if "small-talk" in books else next(iter(books))
        cards = books[stem]
        module = _first_module(cards)
        return _deal(urn, stem, module, cards,
                     lead=f"*{cards[0]['book_title']}*, Module {module}. (Another book: send its name.)\n\n")
    return _deal(urn, s["book"], int(s["module"]), books[s["book"]], current=s.get("current_item"))


def deck_answer(args: dict = None, **kw) -> str:
    args = args or {}
    books, urn = load_books(), _urn(args)
    if not books:
        return NO_ITEMS
    store = _store()
    s = store.session(urn)
    card = None
    if s and s.get("current_item") and s["book"] in books:
        card = next((c for c in books[s["book"]] if c["id"] == s["current_item"]), None)
    if card is None:
        return "Send *next* for a card, or *help*."
    reply = str(args.get("answer", ""))
    if _named(card):
        if _norm(reply) in SHOW:
            verdict = "wrong"
        else:
            chosen = match_choice(reply, card["choices"])
            if chosen is None:
                return "Reply with one of: " + ", ".join(card["choices"]) + ". Or *show* for the book's answer."
            verdict = "right" if chosen == card["answer"] else "wrong"
    else:
        verdict = "shown"
    row = store.record(urn, card["id"], verdict)
    store.save_session(urn, s["book"], int(s["module"]), None)
    tail = ""
    if verdict == "wrong":
        tail = "\nThis one comes back."
    elif row["streak"] == BOX_AT:
        tail = f"\n{'Right' if verdict == 'right' else 'Played'} {BOX_AT} times in a row: in the box."
    return back(card, verdict) + tail + "\n\n*next* for another card."


def deck_score(args: dict = None, **kw) -> str:
    args = args or {}
    books, urn = load_books(), _urn(args)
    if not books:
        return NO_ITEMS
    store = _store()
    s = store.session(urn)
    if not s or s["book"] not in books:
        return "No book yet. Send *small talk*, *empathy*, *deep talk*, *story* or *wit*."
    cards = books[s["book"]]
    module = int(s["module"])
    open_ = [c for c in cards if int(c["module"]) <= module]
    prog = store.progress(urn, s["book"])
    seen = sum(1 for c in open_ if prog.get(c["id"], {}).get("seen"))
    boxed = sum(1 for c in open_ if prog.get(c["id"], {}).get("streak", 0) >= BOX_AT)
    back_again = sum(1 for c in open_ if prog.get(c["id"], {}).get("missed") and prog[c["id"]]["streak"] == 0)
    first = _first_module(cards)
    span = f"Module {module}" if module == first else f"Modules {first} to {module}"
    return (f"*{cards[0]['book_title']}*, {span}: {len(open_)} cards.\n"
            f"Played: {seen}. In the box: {boxed}. Missed and coming back: {back_again}.\n\n"
            "The count in your log is still the score that matters.")


# The tools RiveBot's social-code brain calls; no trigger of their own, so no other brain gets them.
for _name, _fn, _desc in (
    ("deck_help", deck_help, "The Social Code deck: what to send."),
    ("deck_book", deck_book, "Open a book's deck and deal its first card."),
    ("deck_module", deck_module, "Open the cards up to a module and deal one."),
    ("deck_card", deck_card, "Deal the next card."),
    ("deck_answer", deck_answer, "Check a reply against the card and show the book's key."),
    ("deck_score", deck_score, "What is in the box."),
):
    register_tool(name=_name, description=_desc, trigger="")(_fn)
