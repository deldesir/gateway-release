"""The speaker's recordings on WhatsApp: the door, the commands, the sends.

The store is talkmaster's (talkmaster.recordings): originals byte for byte under the recordings
root, takes by talk part, book day and monthly anchor, measures that can be recomputed. This
module is what the WhatsApp side does with it, and it is the operator's alone:

- **The door.** A voice note, an audio file or a video the operator sends on the directory line
  arrives through the Directory sync webhook (contact_sync.macro_sync_dialog asks here first),
  or through a TalkPrep list's attachment branch (recording_intake). It is checked to be his
  BEFORE any file is opened: anyone else's attachment is neither read nor logged. The copy, the
  hash and the row happen in the request (seconds); measuring and every send run in the
  background. The reply is one line, "Saved: talk 75, part 2, take 3." — no duration, no
  measure, nothing played.
- **The commands.** Typed lines are parsed here from the RAW text (RiveScript rewrites words
  before it matches), in Kreyòl, English and French, on the directory line before the router
  and on the chat path where operator captures are decided. No command's first word is a
  workspace keyword (flow_lint's lists).
- **The sends.** A take, a pair, the whole talk, the anchors, an original go back to him only,
  as data: URIs straight through the bridge, from the recordings line (RECORDINGS_WUZAPI_CHANNEL,
  else the directory's CONTACT_SYNC_WUZAPI_CHANNEL; never the default pin). Every send is
  written down (recording_sends); a timeout is 'unknown' and never retried.

Every line he reads comes from talkprep_text (Kreyòl and English); dates are in his zone
(COCKPIT_TZ).
"""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import json
import os
import re
import threading
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from loguru import logger

from app.graph.tools.talkprep_text import t as _t

TOOLSET = "recordings"
MEDIA_PREFIXES = ("audio/", "video/")
_MIB = 1024 * 1024


# ── Settings, read at call time ───────────────────────────────────────────────


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _channel() -> str:
    """The line recordings leave from: never empty means never the gateway's default pin."""
    return (os.getenv("RECORDINGS_WUZAPI_CHANNEL") or os.getenv("CONTACT_SYNC_WUZAPI_CHANNEL") or "").strip()


def _background() -> bool:
    return os.getenv("RECORDINGS_BACKGROUND", "1") == "1"


def _pending_window() -> timedelta:
    """How long after a recording went to the inbox a bare reply ('2', 'pati 2') still places it.
    Inside the flow's own wait (step rec_place) there is no limit: the question was just asked."""
    return timedelta(minutes=_env_int("RECORDINGS_PENDING_MINUTES", 60))


def _part_max_age() -> timedelta:
    """An active part older than this no longer files a recording on its own."""
    return timedelta(hours=_env_int("RECORDINGS_PART_MAX_HOURS", 12))


def _max_media_bytes() -> int:
    return _env_int("RECORDINGS_MAX_SEND_MB", 16) * _MIB


def _max_file_bytes() -> int:
    return _env_int("RECORDINGS_MAX_FILE_MB", 48) * _MIB


MEDIA_ORG_DEFAULT = 3   # the directory's workspace, the one the sweep reads too


def _media_org() -> int:
    """The workspace whose courier files may enter the store: never any workspace's."""
    raw = os.getenv("RECORDINGS_MEDIA_ORG", "").strip()
    return int(raw) if raw.isdigit() else MEDIA_ORG_DEFAULT


def _media_hosts() -> Optional[list[str]]:
    raw = [h.strip() for h in os.getenv("RECORDINGS_MEDIA_HOSTS", "").split(",") if h.strip()]
    return raw or None


def _tz():
    from zoneinfo import ZoneInfo

    return ZoneInfo(os.getenv("COCKPIT_TZ", "America/Port-au-Prince"))


# ── Who: the operator alone ────────────────────────────────────────────────────


def is_operator(urn: Optional[str]) -> bool:
    """The operator's own identities (ADMIN_PHONE), as the directory line knows them. An identity
    without a scheme ('rivebot', a missing X-User-Id) is never the operator."""
    from app.graph.tools.contact_sync import _is_operator

    urn = (urn or "").strip()
    return bool(urn) and ":" in urn and _is_operator(urn)


def _operator_phone() -> str:
    for entry in (x.strip() for x in os.getenv("ADMIN_PHONE", "").split(",")):
        if entry and "@" not in entry:
            digits = re.sub(r"\D", "", entry)
            if digits:
                return digits
    return ""


def _owner(urn: str) -> str:
    """One store for every identity of the operator (his number and his address are one person):
    keyed on his number, as the command line's operator is."""
    return _operator_phone() or re.sub(r"\D", "", urn or "") or (urn or "").strip().lower()


def _phone_for(urn: str) -> str:
    """Where a send goes: the number he wrote from, else his own number. Never anyone else's."""
    scheme, _, value = (urn or "").partition(":")
    if scheme in ("whatsapp", "tel") and re.sub(r"\D", "", value):
        return re.sub(r"\D", "", value)
    return _operator_phone()


def authenticated_urn() -> str:
    """Who the request is from, as the tools API (X-User-Id) or the engine set it; '' when
    nobody is. The recordings never take an identity from a request's body or a tool's
    arguments: a body that names the operator is not the operator."""
    from app.hermes.engine import _current_urn

    return (_current_urn.get() or "").strip()


def _caller(args: dict, kwargs: dict) -> str:
    return authenticated_urn()


def store_available() -> bool:
    """Whether talkmaster's recordings store can be loaded here (an older engine has none)."""
    try:
        import talkmaster.recordings.store  # noqa: F401
    except ImportError:
        return False
    return True


def courier_path(attachment: str):
    """The courier file an attachment names, under the recordings' own rules (the workspace, the
    hosts, the layout); None when it is not one the store may take."""
    from talkmaster.recordings import store

    try:
        return store.attachment_to_path(attachment, org=_media_org(), hosts=_media_hosts())
    except store.AttachmentRefused as e:
        logger.info(f"[recordings] not courier's own copy here: {e}")
        return None


# ── Plumbing ───────────────────────────────────────────────────────────────────


@contextmanager
def _session():
    from app.graph.tools import talkprep

    db, engine = talkprep._get_talkmaster_session()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _spawn(fn: Callable[[], None], name: str) -> None:
    """Measuring, encoding and sending run off the request (the webhook answers within 30 s, a
    RiveBot macro within 10 s); inline when RECORDINGS_BACKGROUND=0 (the tests)."""
    def run():
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - a background failure is logged, never raised into nothing
            logger.warning(f"[recordings] {name} failed: {type(e).__name__}: {e}")

    if not _background():
        run()
        return
    threading.Thread(target=run, name=f"recordings-{name}", daemon=True).start()


def _run_async(coro, timeout: float):
    """One coroutine on an event loop of its own, in a worker thread (contact_sync's pattern):
    whichever thread this runs in, no loop is already running there. Exceptions come back."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(coro)).result(timeout=timeout)


def _can_send() -> bool:
    channel = _channel()
    if not channel:
        return False
    from app.api.middleware.wuzapi_token import wuzapi_token_available

    return wuzapi_token_available(channel)


@dataclass
class Reply:
    """What the directory dialog sends back: the text, the step to wait on, the tappable rows."""

    text: str
    next: str = ""
    rows: list = field(default_factory=list)


# ── Words: what he types ───────────────────────────────────────────────────────
# Draft for the owner's reading: every Kreyòl word in the tables below (rekòdman, koute, konpare,
# tout diskou a, pi bon, non, deplase, ajoute, efase, remèt, pou, orijinal, pati, seksyon, diskou, liv,
# jou, chak mwa, bwat, dènye, premye, take, ak, nan). Accents are folded before matching.

VERBS = (
    ("list", ("rekodman", "recordings", "recording", "enregistrements", "enregistrement")),
    ("whole", ("tout diskou a", "tout diskou", "whole talk", "tout le discours")),
    ("best", ("pi bon", "best", "meilleure", "meilleur")),
    ("play", ("koute", "play", "listen", "ecouter", "ecoute")),
    ("compare", ("konpare", "compare", "comparer")),
    ("label", ("non", "label", "nommer")),
    ("move", ("deplase", "move", "deplacer")),
    ("also", ("ajoute", "also", "aussi")),
    ("delete", ("efase", "delete", "supprimer")),
    ("restore", ("remet", "restore", "retablir")),
    ("before", ("pou", "for", "pour")),
    ("original", ("orijinal", "original")),
    ("anchors", ("anchors", "ancres")),
)
VERB_FIRST_WORDS = sorted({p.split()[0] for _, ps in VERBS for p in ps})

PART = ("pati", "partie", "part", "seksyon", "section")
TALK = ("diskou", "discours", "talk")
BOOK = ("liv", "livre", "book")
DAY = ("jou", "jour", "day", "step", "etape")   # the book counts steps since edition 3.2; day stays
ANCHOR = ("chak mwa", "anchor", "ancre")
INBOX = ("bwat la", "bwat", "inbox", "boite")
TARGETS = (
    ("whole", ("tout diskou a", "tout diskou", "whole talk", "tout le discours")),
    ("first_minute", ("premye minit", "first minute", "premiere minute")),
    ("last_minute", ("denye minit", "last minute", "derniere minute")),
    ("delivery", ("prezantasyon", "delivery", "expose")),
)
WHICH = (
    ("best", ("pi bon", "best", "meilleure", "meilleur")),
    ("latest", ("denye", "latest", "last", "dernier", "derniere")),
    ("first", ("premye", "first", "premier", "premiere")),
)
TAKE = ("take", "prise", "pran")
AND = ("ak", "and", "et", "avec", "vs")
INTO = ("nan", "to", "into", "vers", "dans", "a")
TRAILING_PLAY = ("koute", "play", "ecouter")
TRAILING_COMPARE = ("konpare", "compare", "comparer")

_NUM = re.compile(r"0*(\d{1,3})")
_MONTH = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")
_UNIT = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def _fold(text: str) -> str:
    """Lowercase, accents off, curly quotes straight, spaces collapsed: the store's own fold
    (talkmaster.recordings.words.fold), kept here so that reading a line never imports the store.
    Every operator line is parsed; a store that cannot load must cost only the recordings."""
    s = unicodedata.normalize("NFKD", str(text or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("’", "'").replace("‘", "'").lower()
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class SlotSpec:
    """The slot words he typed, before the store fills in the talk from the active one."""

    talk: Optional[str] = None
    part: Optional[int] = None
    target: Optional[str] = None
    book_unit: Optional[str] = None
    book_day: Optional[int] = None
    anchor: bool = False
    anchor_month: Optional[str] = None
    inbox: bool = False

    def empty(self) -> bool:
        return not (self.talk or self.part or self.target or self.book_unit or self.anchor or self.inbox)

    def words(self) -> str:
        """The slot as the store's own word parser reads it."""
        if self.inbox:
            return "bwat"
        if self.anchor:
            return f"chak mwa {self.anchor_month}" if self.anchor_month else "chak mwa"
        if self.book_unit:
            return f"liv {self.book_unit}" + (f" jou {self.book_day}" if self.book_day else "")
        out = []
        if self.talk:
            out.append(f"diskou {self.talk}")
        if self.target and self.target != "part":
            out.append({"whole": "tout diskou a", "first_minute": "premye minit", "last_minute": "denye minit",
                        "delivery": "prezantasyon"}[self.target])
        if self.part:
            out.append(f"pati {self.part}")
        return " ".join(out)


@dataclass
class Command:
    verb: str                       # list play compare whole best label move also delete restore before original
    slot: SlotSpec = field(default_factory=SlotSpec)  # anchors bare number
    which: object = None            # 'latest' | 'first' | 'best' | take number
    pair: Optional[tuple] = None    # (take a, take b) for compare
    dest: Optional[SlotSpec] = None  # move, also
    label: Optional[str] = None     # label verb: the new label; elsewhere: the version asked for
    number: Optional[int] = None    # a bare number, or the whole talk's number


def _phrase(tokens: list[str], i: int, phrases) -> int:
    """How many tokens a phrase of `phrases` covers at i (the longest), else 0."""
    best = 0
    for p in phrases:
        words = p.split()
        if tokens[i:i + len(words)] == words and len(words) > best:
            best = len(words)
    return best


def _number(tokens: list[str], i: int, digits: int = 3) -> Optional[int]:
    if i < len(tokens):
        m = _NUM.fullmatch(tokens[i])
        if m and len(m.group(1)) <= digits:
            return int(m.group(1))
    return None


def _slot_at(tokens: list[str], i: int) -> tuple[SlotSpec, int]:
    """Read slot words from i on, in any order; stops at the first token that is not one."""
    s = SlotSpec()
    while i < len(tokens):
        moved = False
        for target, phrases in TARGETS:
            n = _phrase(tokens, i, phrases)
            if n:
                s.target, i, moved = target, i + n, True
                break
        if moved:
            continue
        n = _phrase(tokens, i, PART)
        if n and _number(tokens, i + n, 2) is not None:
            s.part, i = _number(tokens, i + n, 2), i + n + 1
            continue
        n = _phrase(tokens, i, TALK)
        if n:
            j = i + n
            if j < len(tokens) and tokens[j] in ("no", "no.", "n°", "nimewo", "number", "numero"):
                j += 1
            if _number(tokens, j) is not None:
                s.talk, i = str(_number(tokens, j)), j + 1
                continue
        n = _phrase(tokens, i, BOOK)
        if n and i + n < len(tokens) and _UNIT.fullmatch(tokens[i + n]):
            s.book_unit, i = tokens[i + n].lstrip("0") or "0", i + n + 1
            continue
        n = _phrase(tokens, i, DAY)
        if n and _number(tokens, i + n, 1) is not None:
            s.book_day, i = _number(tokens, i + n, 1), i + n + 1
            continue
        n = _phrase(tokens, i, ANCHOR)
        if n:
            s.anchor, i = True, i + n
            if i < len(tokens) and _MONTH.fullmatch(tokens[i]):
                s.anchor_month, i = tokens[i], i + 1
            continue
        n = _phrase(tokens, i, INBOX)
        if n:
            s.inbox, i = True, i + n
            continue
        break
    if s.book_day and not s.book_unit:
        return SlotSpec(), -1   # a day with no unit is not a slot
    return s, i


def _which_at(tokens: list[str], i: int):
    """('latest'|'first'|'best'|take number, next index), or (None, i)."""
    n = _phrase(tokens, i, TAKE)
    if n and _number(tokens, i + n) is not None:
        return _number(tokens, i + n), i + n + 1
    for which, phrases in WHICH:
        n = _phrase(tokens, i, phrases)
        if n:
            return which, i + n
    return None, i


def _pair_at(tokens: list[str], i: int):
    """'take 1 ak 4', 'take 1 and take 4', '1 et 4' → ((1, 4), next index), or (None, i)."""
    j = i + _phrase(tokens, i, TAKE)
    a = _number(tokens, j)
    if a is None:
        return None, i
    j += 1
    n = _phrase(tokens, j, AND)
    if not n:
        return None, i
    j += n
    j += _phrase(tokens, j, TAKE)
    b = _number(tokens, j)
    if b is None:
        return None, i
    return (a, b), j + 1


def _split_label(raw: str) -> tuple[str, Optional[str]]:
    head, sep, tail = (raw or "").partition(":")
    if not sep:
        return raw, None
    return head, re.sub(r"\s+", " ", tail).strip()


def parse(text: Optional[str]) -> Optional[Command]:
    """The recordings command a line is, or None. Strict: every word must be one the grammar
    knows, so conversation is never taken for a command."""
    raw = str(text or "").strip()
    if not raw:
        return None
    head, label = _split_label(raw)
    head = re.sub(r"[.!?;,]+(\s|$)", r"\1", head)
    tokens = _fold(head).split()
    if not tokens:
        return None
    verb, i = None, 0
    for name, phrases in VERBS:
        n = _phrase(tokens, 0, phrases)
        if n:
            verb, i = name, n
            break
    # the label verb's own words when there is no colon: what follows the take
    raw_tokens = head.split()

    if verb is None:
        if len(tokens) == 1 and _NUM.fullmatch(tokens[0]) and label is None:
            return Command("number", number=int(_NUM.fullmatch(tokens[0]).group(1)))
        slot, j = _slot_at(tokens, 0)
        if j < 0 or slot.empty():
            return None
        if j < len(tokens) and _phrase(tokens, j, TRAILING_PLAY) and j + 1 == len(tokens):
            return Command("anchors" if slot.anchor and not slot.anchor_month else "play", slot=slot, label=label)
        if j < len(tokens) and _phrase(tokens, j, TRAILING_COMPARE) and j + 1 == len(tokens):
            return Command("compare", slot=slot, label=label)
        if j != len(tokens) or label is not None:
            return None
        return Command("slot", slot=slot)

    if verb == "anchors":
        return Command("anchors") if i == len(tokens) and label is None else None
    if verb == "whole":
        which, number = None, None
        while i < len(tokens):
            w, j = _which_at(tokens, i)
            if w in ("best", "latest"):
                which, i = w, j
                continue
            n = _phrase(tokens, i, TALK)
            if _number(tokens, i + n) is not None:
                number, i = _number(tokens, i + n), i + n + 1
                continue
            break
        if i != len(tokens):
            return None
        return Command("whole", which=which or "best", number=number, label=label)
    if verb in ("move", "also"):
        src, i = _slot_at(tokens, i)
        which, i = _which_at(tokens, i) if i >= 0 else (None, -1)
        if i < 0:
            return None
        n = _phrase(tokens, i, INTO)
        if not n:
            return None
        dest, j = _slot_at(tokens, i + n)
        if j < 0 or j != len(tokens) or dest.empty() or label is not None:
            return None
        return Command(verb, slot=src, which=which, dest=dest)

    slot, which, pair = SlotSpec(), None, None
    while i < len(tokens):
        if verb == "compare" and pair is None:
            p, j = _pair_at(tokens, i)
            if p:
                pair, i = p, j
                continue
        if slot.empty():   # slot words first: 'last minute' is a part of the talk, not 'the latest'
            s, j = _slot_at(tokens, i)
            if j < 0:
                return None
            if j > i:
                slot, i = s, j
                continue
        if which is None:
            w, j = _which_at(tokens, i)
            if w is not None:
                which, i = w, j
                continue
        break
    if verb == "label" and label is None and i < len(tokens) and not slot.empty() and which is not None:
        # 'label part 2 take 3 slow': the rest is the label, as he typed it
        label = " ".join(raw_tokens[i:]).strip() or None
        i = len(tokens)
    if i != len(tokens):
        return None
    if verb in ("best", "label", "delete", "restore", "original", "before") and slot.empty():
        # the verb alone is a word ('non', 'delete', 'for'), not a command: it is left to the router
        return None
    if verb in ("play", "compare") and slot.empty() and which is None and pair is None:
        # 'Koute!', 'Écoute.', 'compare': how a thought starts. A play or a compare names what
        # (koute pati 2, koute dènye, konpare take 1 ak 4); the verb alone goes to the router.
        return None
    if verb == "before" and slot.inbox:
        return None
    if verb == "label" and which is None:
        return None
    return Command(verb, slot=slot, which=which, pair=pair, label=label)


def is_command(text: Optional[str]) -> bool:
    cmd = parse(text)
    return cmd is not None and cmd.verb != "number"


# ── Words he reads ─────────────────────────────────────────────────────────────


def _local(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_tz())


def _when(take, args) -> str:
    months = _t("rec_months", args).split()
    if take.recorded_on:
        d = take.recorded_on
        return f"{d.day} {months[d.month - 1]}"
    lt = _local(take.received_at)
    return f"{lt.day} {months[lt.month - 1]} {lt:%H:%M}"


def _dur(seconds: Optional[float]) -> str:
    if seconds is None:
        return ""
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"


def _minutes(minutes, source, args) -> str:
    if not minutes or source == "none":
        return ""
    return _t("rec_minutes_invented" if source == "invented" else "rec_minutes", args, m=minutes)


def describe(slot, args, *, short: bool = False) -> str:
    """A slot (a Take, a RecordingLink or a Slot) in his words; short: the part of the talk alone."""
    scope = getattr(slot, "scope", None)
    if scope == "talk":
        target = getattr(slot, "target", None) or "part"
        if target == "part":
            inner = _t("rec_part_n", args, part=getattr(slot, "part_seq", None) or "?")
        else:
            inner = _t(f"rec_target_{target}", args)
        if short:
            return inner
        return _t("rec_talk_n", args, talk=getattr(slot, "talk_number", None) or "?") + ", " + inner
    if scope == "book":
        return _t("rec_slot_book", args, unit=getattr(slot, "book_unit", "?"), day=getattr(slot, "book_day", "?"))
    if scope == "anchor":
        return _t("rec_slot_anchor", args, month=getattr(slot, "anchor_month", "?"))
    return _t("rec_slot_inbox", args)


def _take_line(take, args) -> str:
    bits = [_t("rec_take", args, n=take.take_no), _when(take, args)]
    if take.decode_error:
        bits.append(_t("rec_does_not_play_short", args))
    elif take.duration_seconds is not None:
        mins = _minutes(take.part_minutes, take.minutes_source, args) if take.target == "part" else ""
        bits.append(_dur(take.duration_seconds) + (f" {mins}" if mins else ""))
    if take.is_best:
        bits.append("⭐")
    if take.label:
        bits.append(_t("rec_quoted", args, label=take.label))
    return "• " + " · ".join(bits)


def _slot_error(e, args) -> str:
    from talkmaster.recordings.slots import PartNotFound, TalkNotFound

    if isinstance(e, PartNotFound):
        parts = "\n".join(_t("rec_part_row", args, n=n, title=title) for n, title in e.parts)
        return _t("rec_part_not_found", args, part=e.part_seq, parts=parts)
    if isinstance(e, TalkNotFound):
        return _t("rec_talk_not_found", args)
    msg = str(e)
    if msg == "which talk?":
        return _t("rec_which_talk", args)
    if msg == "which part?":
        return _t("rec_which_part", args)
    if "unit" in msg:
        return _t("rec_unit_unknown", args)
    return _t("rec_slot_unknown", args)


# ── The store's view of what he named ──────────────────────────────────────────


def _adopt_talkprep_talk(db, owner: str, urn: str) -> None:
    """The recordings have no active talk yet: take the one he is preparing (TalkPrep's), so a
    recording asks 'which part?' of that talk instead of 'which talk?'."""
    from talkmaster.database import Revision, Talk
    from talkmaster.recordings import slots

    if slots.active(db, owner)["talk_id"]:
        return
    from app.graph.tools import _talk_context as tctx

    ctx = tctx.get(urn)
    if not ctx.get("talk_id"):
        return
    talk = db.get(Talk, int(ctx["talk_id"]))
    if talk is None:
        return
    lang = None
    if ctx.get("revision_name"):
        rev = db.query(Revision).filter_by(version_name=ctx["revision_name"]).first()
        if rev is not None and rev.talk_id == talk.id:
            lang = rev.language
    try:
        slots.set_active_talk(db, owner, slots.talk_number_of(talk), language=lang, import_missing=False)
    except Exception as e:  # noqa: BLE001 - the inbox then asks for the talk too
        logger.debug(f"[recordings] TalkPrep's talk not adopted: {e}")


def _slot(db, owner: str, spec: SlotSpec, *, bare_number: bool = False):
    """The store's Slot for what he typed (the talk filled from the label before or the active
    talk); None when nothing was named."""
    from talkmaster.recordings import slots

    if spec is None or spec.empty():
        return None
    return slots.slot_from_words(db, owner, spec.words(), bare_number=bare_number)


def _resolved(db, owner: str, slot):
    """The slot as the store files it (a unit named by its number, as its slug), for the reply."""
    from types import SimpleNamespace

    from talkmaster.recordings import slots

    return SimpleNamespace(**slots.check_slot(db, owner, slot))


def _pending(db, owner: str, *, step: str):
    from talkmaster.recordings import slots
    from talkmaster.recordings.store import utcnow

    since = None if step.startswith("rec_") else utcnow() - _pending_window()
    return slots.pending_batch(db, owner, since=since), since


def _part_rows(db, owner: str, args) -> list[dict]:
    """The active talk's parts as tappable rows (a reply to 'which part?')."""
    from talkmaster.database import Talk
    from talkmaster.recordings import slots

    from app.graph.tools.contact_sync import option

    talk_id = slots.active(db, owner)["talk_id"]
    talk = db.get(Talk, talk_id) if talk_id else None
    if talk is None:
        return []
    return [option(str(n), _t("rec_part_title", args, n=n), title or "")
            for n, title, _m, _s in slots.outline_parts(talk)[:10]]


def row_titles() -> list[str]:
    """Every row title the recordings can send through the directory dialog, in every language
    it speaks (flow_lint checks none starts with a keyword)."""
    return [_t("rec_part_title", {"lang": lang}, n=n) for lang in ("ht", "en", "fr") for n in range(1, 11)]


def _inbox_question(db, owner: str, args, count: int) -> Reply:
    from talkmaster.recordings import slots

    talk = slots.active(db, owner)["talk_number"]
    if talk:
        return Reply(_t("rec_inbox_ask", args, n=count, talk=talk), "rec_place", _part_rows(db, owner, args))
    return Reply(_t("rec_inbox_ask_talk", args, n=count), "rec_place")


# ── The door: a recording arrives ──────────────────────────────────────────────


def media_attachments(attachments) -> list[str]:
    """The attachments that are sound or pictures in motion ('audio/…', 'video/…'), as sent.
    A list, a JSON list in a string, or one 'type:url' string; anything else is not media."""
    if isinstance(attachments, str):
        raw = attachments.strip()
        if raw.startswith("["):
            try:
                attachments = json.loads(raw)
            except ValueError:
                attachments = []
        else:
            attachments = [raw] if raw else []
    out = []
    for a in attachments or []:
        ctype = str(a or "").partition(":")[0].strip().lower()
        if ctype.startswith(MEDIA_PREFIXES):
            out.append(str(a))
    return out


def _measure_later(recording_ids: list[int]) -> None:
    def job():
        from talkmaster.database import Recording
        from talkmaster.recordings import measure

        with _session() as db:
            for rid in recording_ids:
                rec = db.get(Recording, rid)
                if rec is not None:
                    measure.measure_recording(db, rec)

    if recording_ids:
        _spawn(job, "measure")


def intake(urn: str, attachments, *, text: str = "", msg_id: str = "", msg_uuid: str = "",
           received_on: str = "", lang=None) -> Optional[Reply]:
    """Keep the operator's recording and say where it went; None when this is not his, or not a
    recording (an image, a spreadsheet: those go on as before). Nothing is opened before the
    operator is known."""
    if not is_operator(urn):
        return None
    media = media_attachments(attachments)
    if not media:
        return None
    args = {"lang": lang} if lang else {}
    from talkmaster.recordings import slots, store

    owner = _owner(urn)
    saved, new_ids, failed = [], [], 0
    with _session() as db:
        _adopt_talkprep_talk(db, owner, urn)
        for i, att in enumerate(media):
            eid = (msg_id or "").strip()
            if eid and i:
                eid = f"{eid}#{i}"   # one message, one WhatsApp id; a second file gets its own key
            try:
                ctype, _url = store.parse_attachment(att)
                path = store.attachment_to_path(att, org=_media_org(), hosts=_media_hosts())
            except store.AttachmentRefused as e:
                logger.warning(f"[recordings] the operator's attachment was not taken: {e}")
                failed += 1
                continue
            try:
                received = store.to_utc(received_on) if received_on else None
            except ValueError:   # an odd date never costs the recording: it is then the time it came
                received = None
            try:
                rec = store.ingest(db, owner, path, content_type=ctype, external_id=eid or None,
                                   received_at=received, caption=text or None, source="whatsapp",
                                   source_ref=att)
                link = slots.attribute(db, owner, rec, caption=text or None, part_max_age=_part_max_age())
            except Exception as e:  # noqa: BLE001 - the sweep finds it again; he is told now
                db.rollback()
                logger.warning(f"[recordings] intake failed: {type(e).__name__}: {e}")
                failed += 1
                continue
            if rec.is_new:
                new_ids.append(rec.id)
            saved.append((rec, link))
        if not saved:
            return Reply(_t("rec_not_saved", args))
        lines, pending = [], False
        for rec, link in saved:
            if link.scope == "inbox" and link.attributed_by == "pending":
                pending = True
                if not rec.is_new:
                    lines.append(_t("rec_saved_again", args, slot=describe(link, args), n=link.take_no))
                continue
            key = "rec_saved" if rec.is_new else "rec_saved_again"
            lines.append(_t(key, args, slot=describe(link, args), n=link.take_no))
            if rec.decode_error:
                lines.append(_t("rec_does_not_play", args))
        if failed:
            lines.append(_t("rec_not_saved", args))
        reply = Reply("\n".join(lines))
        if pending:
            batch, _since = _pending(db, owner, step="")
            ask = _inbox_question(db, owner, args, max(1, len(batch)))
            if any(rec.decode_error for rec, _l in saved):
                ask.text += "\n" + _t("rec_does_not_play", args)
            reply = Reply("\n".join([*lines, ask.text]).strip(), ask.next, ask.rows)
    _measure_later(new_ids)
    return reply


# ── The commands ───────────────────────────────────────────────────────────────


def _send_later(owner: str, phone: str, kind: str, build: Callable, args) -> None:
    """Make the file and send it in the background; write the send down either way."""
    from app.api.middleware import wuzapi_client

    channel = _channel()

    def job():
        from talkmaster.recordings import media, store

        with _session() as db:
            try:
                made = build(db)
            except media.MediaError as e:
                logger.info(f"[recordings] nothing to send: {e}")
                _tell(phone, _t("rec_does_not_play", args), channel)
                return
            if made is None:
                return
            mode, path, seconds, size, link_ids, mime, filename = made
            limit = _max_file_bytes() if mode == "file" else _max_media_bytes()
            if size > limit:
                store.record_send(db, owner, kind, link_ids, bytes=size, seconds=seconds, status="failed")
                _tell(phone, _t("rec_too_big", args, mb=round(size / _MIB, 1)), channel)
                return
            b64 = base64.b64encode(path.read_bytes()).decode("ascii")
            if mode == "audio":
                coro = wuzapi_client.send_audio(phone, b64, channel=channel, seconds=int(round(seconds or 0)))
            elif mode == "video":
                coro = wuzapi_client.send_video(phone, b64, channel=channel, mime_type=mime)
            else:
                coro = wuzapi_client.send_file(phone, b64, filename, channel=channel, mime_type=mime)
            status, msg_id = "failed", None
            try:
                msg_id = _run_async(coro, timeout=wuzapi_client._media_timeout() + 30)
                status = "sent" if msg_id is not None else "failed"
            except (wuzapi_client.SendTimeout, concurrent.futures.TimeoutError):
                status = "unknown"   # it may still arrive: never sent twice
            store.record_send(db, owner, kind, link_ids, bytes=size, seconds=seconds, wuzapi_id=msg_id or None,
                              status=status)
            logger.info(f"[recordings] send {kind}: {status} ({size} bytes)")
            if status == "failed":
                _tell(phone, _t("rec_send_failed", args), channel)

    _spawn(job, f"send-{kind}")


def _tell(phone: str, text: str, channel: str) -> None:
    """A short line straight to him, on the recordings line, when a send could not be made."""
    if not channel or not phone:
        return
    from app.api.middleware.wuzapi_client import send_text

    try:
        _run_async(send_text(phone, text, channel=channel), timeout=30)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[recordings] could not tell the operator: {e}")


def _derived(d, kind_mode="audio", mime="audio/ogg", filename="") -> tuple:
    return (kind_mode, d.path, d.seconds, d.bytes, list(d.link_ids), mime, filename)


def _what(take, args) -> str:
    out = _t("rec_what_take", args, slot=describe(take, args), n=take.take_no, when=_when(take, args))
    if take.duration_seconds is not None:
        out += f", {_dur(take.duration_seconds)}"
    return out


def _sending(owner, phone, kind, build, what: str, args) -> str:
    if not _can_send():
        return _t("rec_send_off", args)
    _send_later(owner, phone, kind, build, args)
    return _t("rec_sending", args, what=what)


def _play_take(db, owner, phone, take, args) -> str:
    from talkmaster.recordings import media

    if take.decode_error:
        return _t("rec_does_not_play", args)
    video = take.media == "video" and (take.content_type or "").split(";")[0].strip() in ("video/mp4", "video/3gpp")
    link_id = take.link_id

    def build(db2):
        if video:
            o = media.original(db2, link_id)
            return ("video", o.path, take.duration_seconds, o.size_bytes, [link_id], o.content_type, o.filename)
        return _derived(media.voice_note(db2, link_id))

    return _sending(owner, phone, "take", build, _what(take, args), args)


def _list(db, owner, cmd: Command, args) -> str:
    """What is kept: one slot's takes in detail, or a talk's parts, or everything at a glance."""
    from talkmaster.recordings import query, slots

    spec, label = cmd.slot, cmd.label
    if spec.inbox:
        takes = query.inbox(db, owner)
        if not takes:
            return _t("rec_inbox_empty", args)
        return "\n".join([_t("rec_inbox_title", args)] + [_take_line(t, args) for t in takes])
    if spec.anchor:
        takes = query.chronological(query.list_takes(db, owner, scope="anchor", label=label))
        if not takes:
            return _t("rec_anchors_none", args)
        return "\n".join([_t("rec_anchors_title", args)]
                         + [f"{_take_line(t, args)} · {t.anchor_month}" for t in takes])
    if spec.book_unit:
        from talkmaster.recordings.units import unit_slug

        try:
            unit = unit_slug(spec.book_unit)
        except ValueError:
            return _t("rec_unit_unknown", args)
        takes = query.list_takes(db, owner, scope="book", book_unit=unit, book_day=spec.book_day, label=label)
        if not takes:
            return _t("rec_none_here", args, slot=_t("rec_slot_book_unit", args, unit=unit))
        return "\n".join([_t("rec_list_title_book", args, unit=unit)]
                         + [f"{_take_line(t, args)} · {_t('rec_day', args, day=t.book_day)}" for t in takes])
    slot = _slot(db, owner, spec) if not spec.empty() else None
    if slot is not None and slot.scope == "talk" and (slot.part_seq or (slot.target and slot.target != "part")):
        takes = query.takes_in_slot(db, owner, slot)
        if label is not None:
            takes = [t for t in takes if (t.label or "").casefold() == label.casefold()]
        if not takes:
            return _t("rec_none_here", args, slot=describe(slot, args))
        first = takes[0]
        head = _t("rec_list_title_part", args, slot=describe(first, args))
        if first.part_title:
            head += f" · {first.part_title}"
        mins = _minutes(first.part_minutes, first.minutes_source, args) if first.target == "part" else ""
        if mins:
            head += f" ({mins})"
        return "\n".join([head] + [_take_line(t, args) for t in takes])

    # a talk's parts, or everything: one line a slot, the talk he works on first
    number = slot.talk_number if slot is not None and slot.scope == "talk" else None
    takes = query.list_takes(db, owner, label=label)
    if number is not None:
        takes = [t for t in takes if t.scope == "talk" and t.talk_number == number]
    if not takes:
        return _t("rec_none_here", args, slot=_t("rec_talk_n", args, talk=number)) if number else _t("rec_none", args)
    active = number or slots.active(db, owner)["talk_number"]
    lines = [_t("rec_list_title", args)]
    order = {k: i for i, k in enumerate(slots.TARGETS)}
    for n in sorted({t.talk_number for t in takes if t.scope == "talk"}, key=lambda x: (x != active, int(x))):
        lines += ["", "*" + _t("rec_talk_n", args, talk=n).capitalize() + "*"]
        groups: dict = {}
        for t in takes:
            if t.scope == "talk" and t.talk_number == n:
                groups.setdefault((order.get(t.target or "part", 9), t.part_seq or 0), []).append(t)
        for _key, group in sorted(groups.items()):
            latest = query.chronological(group)[-1]
            best = max((t for t in group if t.is_best), key=lambda t: t.take_no, default=None)
            what = describe(latest, args, short=True)
            if latest.part_title:
                what += f" · {latest.part_title}"
            mins = _minutes(latest.part_minutes, latest.minutes_source, args) if latest.target == "part" else ""
            if mins:
                what += f" ({mins})"
            lines.append(_t("rec_list_part", args, what=what, count=len(group), when=_when(latest, args),
                            best=(" · " + _t("rec_list_best", args, n=best.take_no)) if best else ""))
    inbox = [t for t in takes if t.scope == "inbox"]
    if inbox:
        lines += ["", _t("rec_list_inbox", args, count=len(inbox))]
    units = sorted({t.book_unit for t in takes if t.scope == "book"})
    if units:
        lines += ["", _t("rec_list_book", args, units=", ".join(units))]
    months = sorted({t.anchor_month for t in takes if t.scope == "anchor"})
    if months:
        lines += ["", _t("rec_list_anchors", args, months=", ".join(months))]
    return "\n".join(lines).strip()


def _take(db, owner, spec: SlotSpec, which, *, label=None, include_deleted=False):
    """(take, slot) for what he named; which defaults to the latest. Raises SlotError."""
    from talkmaster.recordings import query

    slot = _slot(db, owner, spec)
    if slot is None:
        return None, None
    take = query.get_take(db, owner, slot, which if which is not None else "latest", label=label,
                          include_deleted=include_deleted)
    return take, slot


def _latest_anywhere(db, owner):
    from talkmaster.recordings import query

    takes = query.list_takes(db, owner, current_only=False)
    return max(takes, key=lambda t: (t.received_at, t.link_id)) if takes else None


def _whole(db, owner, phone, number, which, label, args) -> str:
    """The whole talk, part by part, from the best (else the latest) take of each part, or from
    the latest of each: chosen now (what is missing is said plainly), made and sent in the
    background."""
    from talkmaster import bridge
    from talkmaster.recordings import media, query, slots
    from talkmaster.recordings.slots import Slot

    number = str(number or slots.active(db, owner)["talk_number"] or "")
    if not number:
        return _t("rec_which_talk", args)
    lang = slots._language_for(db, owner, number)
    talk = bridge.find_talk(db, number, lang)
    if talk is None:
        return _t("rec_talk_not_found", args)
    picks, missing, minutes, sources = [], [], 0, set()
    for seq, _title, mins, source in slots.outline_parts(talk):
        slot = Slot.talk(number, seq, language=lang)
        t = query.get_take(db, owner, slot, "best", label=label) if which == "best" else None
        t = t or query.get_take(db, owner, slot, "latest", label=label)
        minutes += mins or 0
        sources.add(source)
        if t is None or t.decode_error:
            missing.append(seq)
        else:
            picks.append(t)
    if not picks:
        return _t("rec_whole_none", args, talk=number)
    ids = [t.link_id for t in picks]
    source = "outline" if sources == {"outline"} else ("none" if sources <= {"none"} else "invented")

    def build(db2):
        return _derived(media.sequence(db2, ids, kind="whole", gap=media.PART_GAP_S, tone=False))

    head = _t("rec_whole_best" if which == "best" else "rec_whole_latest", args, talk=number,
              dur=_dur(sum(t.duration_seconds or 0 for t in picks)))
    against = _minutes(minutes, source, args)
    if against:
        head += f" {against}"
    if missing:
        head += "\n" + _t("rec_whole_missing", args, parts=", ".join(str(n) for n in missing))
    return _sending(owner, phone, "whole", build, head, args)


def handle(urn: str, cmd: Command, *, step: str = "", lang=None) -> Reply:
    """Run one command for the operator (already checked) and say what happened."""
    from talkmaster.recordings import media
    from talkmaster.recordings.slots import SlotError

    args = {"lang": lang} if lang else {}
    owner, phone = _owner(urn), _phone_for(urn)
    with _session() as db:
        _adopt_talkprep_talk(db, owner, urn)
        try:
            return _handle(db, urn, owner, phone, cmd, step, args)
        except SlotError as e:
            db.rollback()
            return Reply(_slot_error(e, args), "rec_place" if step.startswith("rec_") else "")
        except media.MediaError:
            return Reply(_t("rec_does_not_play", args))


def _handle(db, urn, owner, phone, cmd: Command, step: str, args) -> Reply:
    from talkmaster.recordings import media, query, slots

    # A reply that places what waits in the inbox: a number, a part, a slot.
    if cmd.verb in ("number", "slot"):
        batch, since = _pending(db, owner, step=step)
        if batch and cmd.verb == "slot" and cmd.slot.talk and not cmd.slot.part and not cmd.slot.target:
            # 'diskou 75' while recordings wait: that is the talk; its part is asked, with its rows
            talk = slots.set_active_talk(db, owner, cmd.slot.talk)
            _talkprep_follow(db, urn, talk)
            return _inbox_question(db, owner, args, len(batch))
        if batch:
            if cmd.verb == "number":
                slot = slots.slot_from_words(db, owner, str(cmd.number), bare_number=True)
            else:
                slot = _slot(db, owner, cmd.slot)
            if slot is None:
                return Reply(_t("rec_which_part", args), "rec_place")
            placed = slots.place_pending(db, owner, slot, since=since)
            if not placed:
                return Reply(_t("rec_nothing_waits", args))
            return Reply(_t("rec_placed", args, n=len(placed), slot=describe(placed[0], args),
                            takes=", ".join(str(link.take_no) for link in placed)))
        if cmd.verb == "number":
            return Reply("")   # not reached: command_reply hands a bare number on when nothing waits
        return _set_slot(db, urn, owner, cmd.slot, args)

    if cmd.verb == "list":
        return Reply(_list(db, owner, cmd, args))

    if cmd.verb == "anchors":
        if not query.list_takes(db, owner, scope="anchor"):
            return Reply(_t("rec_anchors_none", args))

        def build(db2):
            d = media.anchors(db2, owner)
            return _derived(d) if d is not None else None

        return Reply(_sending(owner, phone, "anchors", build, _t("rec_what_anchors", args), args))

    if cmd.verb == "whole":
        return Reply(_whole(db, owner, phone, cmd.number, cmd.which, cmd.label, args))

    if cmd.verb == "play":
        spec = cmd.slot
        if spec.empty() and cmd.which in (None, "latest"):
            take = _latest_anywhere(db, owner)   # 'koute dènye': the last thing he recorded
            if take is None:
                return Reply(_t("rec_none", args))
            return Reply(_play_take(db, owner, phone, take, args))
        if spec.empty():
            # 'koute premye', 'koute pi bon', 'koute take 3': of the part he works on
            slot = slots.active_slot(db, owner)
            if slot is None:
                return Reply(_t("rec_which_part", args))
            take = query.get_take(db, owner, slot, cmd.which, label=cmd.label)
            if take is None:
                return Reply(_no_take(slot, cmd.which, args))
            return Reply(_play_take(db, owner, phone, take, args))
        if spec.anchor and not spec.anchor_month:
            return _handle(db, urn, owner, phone, Command("anchors"), step, args)
        take, slot = _take(db, owner, spec, cmd.which, label=cmd.label)
        if take is None and slot is not None and slot.scope == "talk" and slot.target == "whole":
            return Reply(_whole(db, owner, phone, slot.talk_number, "best", cmd.label, args))
        if take is None:
            return Reply(_no_take(slot, cmd.which, args))
        return Reply(_play_take(db, owner, phone, take, args))

    if cmd.verb == "compare":
        spec = cmd.slot
        if spec.book_unit:
            from talkmaster.recordings.units import unit_slug

            try:
                unit = unit_slug(_slot(db, owner, spec).book_unit)
            except ValueError:
                return Reply(_t("rec_unit_unknown", args))
            if _book_days(db, owner, unit) < 2:
                return Reply(_t("rec_book_pair_none", args, unit=unit))

            def build(db2):
                d = media.book_pair(db2, owner, unit)
                return _derived(d, filename="") if d is not None else None

            return Reply(_sending(owner, phone, "pair", build, _t("rec_what_book_pair", args, unit=unit), args))
        if spec.anchor:
            return _handle(db, urn, owner, phone, Command("anchors"), step, args)
        slot = _slot(db, owner, spec) if not spec.empty() else slots.active_slot(db, owner)
        if slot is None:
            return Reply(_t("rec_which_part", args))
        if cmd.pair:
            a = query.get_take(db, owner, slot, cmd.pair[0], label=cmd.label)
            b = query.get_take(db, owner, slot, cmd.pair[1], label=cmd.label)
            if a is None or b is None:
                return Reply(_no_take(slot, cmd.pair[0] if a is None else cmd.pair[1], args))
        else:
            a = query.get_take(db, owner, slot, "first", label=cmd.label)
            b = query.get_take(db, owner, slot, "latest", label=cmd.label)
            if a is None or b is None or a.link_id == b.link_id:
                return Reply(_t("rec_compare_need_two", args, slot=describe(slot, args)))
        if a.decode_error or b.decode_error:
            return Reply(_t("rec_does_not_play", args))
        ids = (a.link_id, b.link_id)

        def build(db2):
            return _derived(media.pair(db2, ids[0], ids[1]))

        what = _t("rec_what_pair", args, slot=describe(slot, args), a=a.take_no, b=b.take_no)
        return Reply(_sending(owner, phone, "pair", build, what, args))

    if cmd.verb == "before":
        slot = _slot(db, owner, cmd.slot)
        slots.set_label_before(db, owner, slot)
        return Reply(_t("rec_before_ok", args, slot=describe(_resolved(db, owner, slot), args),
                        minutes=slots.LABEL_MINUTES))

    # the verbs that change one take
    if cmd.slot.empty():
        return Reply(_t("rec_which_part", args))
    if cmd.verb in ("best", "label", "delete", "restore") and cmd.which is None:
        return Reply(_t("rec_which_take", args))
    which = cmd.which if cmd.which is not None else "latest"
    if cmd.verb == "restore" and not isinstance(which, int):
        return Reply(_t("rec_which_take", args))
    slot = _slot(db, owner, cmd.slot)
    link = query.get_link(db, owner, slot, which, include_deleted=cmd.verb == "restore")
    if link is None:
        return Reply(_no_take(slot, which, args))
    if cmd.verb == "original":
        take = query.get_take(db, owner, slot, which)
        lid = link.id

        def build(db2):
            o = media.original(db2, lid)
            return ("file", o.path, take.duration_seconds, o.size_bytes, [lid],
                    o.content_type or "application/octet-stream", o.filename)

        return Reply(_sending(owner, phone, "original", build, _t("rec_what_original", args,
                                                                     slot=describe(link, args), n=link.take_no), args))
    if cmd.verb == "best":
        slots.mark_best(db, link)
        return Reply(_t("rec_best_ok", args, slot=describe(link, args), n=link.take_no)
                     + (" " + _t("rec_quoted", args, label=link.label) if link.label else ""))
    if cmd.verb == "label":
        slots.set_label(db, link, cmd.label)
        if link.label:
            return Reply(_t("rec_label_ok", args, slot=describe(link, args), n=link.take_no, label=link.label))
        return Reply(_t("rec_label_cleared", args, slot=describe(link, args), n=link.take_no))
    if cmd.verb == "delete":
        if link.deleted_at is not None:
            return Reply(_no_take(slot, which, args))
        slots.delete(db, link)
        return Reply(_t("rec_delete_ok", args, slot=describe(link, args), n=link.take_no))
    if cmd.verb == "restore":
        if link.deleted_at is None:
            return Reply(_t("rec_restore_already", args, slot=describe(link, args), n=link.take_no))
        back = slots.restore(db, link)
        return Reply(_t("rec_restore_ok", args, slot=describe(back, args), n=back.take_no))
    if cmd.verb == "move":
        dest = _slot(db, owner, cmd.dest)
        if dest is None:
            return Reply(_t("rec_which_part", args))
        old = (describe(link, args), link.take_no)
        new = slots.move(db, link, dest)
        return Reply(_t("rec_move_ok", args, slot=old[0], n=old[1], dest=describe(new, args), m=new.take_no))
    if cmd.verb == "also":
        # The same recording counted in a second slot (the baseline is also unit one's day one
        # and month zero's anchor); the first take stays where it is.
        if link.scope == "inbox":
            return Reply(_t("rec_also_inbox", args))
        dest = _slot(db, owner, cmd.dest)
        if dest is None or dest.scope == "inbox":
            return Reply(_t("rec_which_part", args))
        there, new = slots.also(db, link, dest)
        key = "rec_also_ok" if new else "rec_also_already"
        return Reply(_t(key, args, slot=describe(link, args), n=link.take_no, dest=describe(there, args),
                        m=there.take_no))
    return Reply(_t("rec_help", args))


def _book_days(db, owner, unit) -> int:
    from talkmaster.recordings import query

    return len({t.book_day for t in query.list_takes(db, owner, scope="book", book_unit=unit)})


def _no_take(slot, which, args) -> str:
    where = describe(slot, args) if slot is not None else ""
    if isinstance(which, int):
        return _t("rec_no_take_n", args, slot=where, n=which)
    return _t("rec_none_here", args, slot=where)


def _set_slot(db, urn, owner, spec: SlotSpec, args) -> Reply:
    """A slot named alone, with nothing waiting: the talk (and part) new recordings go to, or the
    label for the next ones (a book day, this month's anchor), or the inbox's list."""
    from talkmaster.recordings import slots

    if spec.inbox:
        return Reply(_list(db, owner, Command("list", slot=spec), args))
    if spec.book_unit or spec.anchor or (spec.target and spec.target != "part"):
        slot = _slot(db, owner, spec)
        slots.set_label_before(db, owner, slot)
        return Reply(_t("rec_before_ok", args, slot=describe(_resolved(db, owner, slot), args),
                        minutes=slots.LABEL_MINUTES))
    if spec.talk:
        talk = slots.set_active_talk(db, owner, spec.talk)
        _talkprep_follow(db, urn, talk)
        if spec.part:
            slots.set_active_part(db, owner, spec.part)
            return Reply(_t("rec_active_part", args, talk=slots.talk_number_of(talk), part=spec.part))
        return Reply(_t("rec_active_talk", args, talk=slots.talk_number_of(talk)))
    if spec.part:
        slots.set_active_part(db, owner, spec.part)
        return Reply(_t("rec_active_part", args, talk=slots.active(db, owner)["talk_number"], part=spec.part))
    return Reply(_t("rec_help", args))


def _talkprep_follow(db, urn: str, talk) -> None:
    """'diskou 75' is also the talk he prepares: TalkPrep's active talk follows (its one revision
    adopted), as `use talk 75` would."""
    from talkmaster.database import Revision

    from app.graph.tools import _talk_context as tctx

    if tctx.get(urn).get("talk_id") == talk.id:
        return
    tctx.set_talk(urn, talk.id)
    revs = db.query(Revision).filter_by(talk_id=talk.id).all()
    if len(revs) == 1:
        tctx.set_revision(urn, revs[0].version_name)


def command_reply(urn: str, text: str, *, step: str = "", lang=None, numbers: bool = True) -> Optional[Reply]:
    """The reply to a typed line when it is a recordings command (or, with something waiting in
    the inbox, a reply that places it); None when it is neither, or not the operator's.

    A bare number is a recording's part only when one waits for it, and only where it cannot be
    a menu's choice: never inside another dialog's step, never on the chat path (numbers=False)."""
    if not is_operator(urn):
        return None
    cmd = parse(text)
    if cmd is None:
        return None
    if cmd.verb == "number":
        if not numbers or (step and not step.startswith("rec_")):
            return None
        with _session() as db:
            batch, _since = _pending(db, _owner(urn), step=step)
        if not batch:
            if step.startswith("rec_"):
                # the answer to "which part?" after what waited was placed from another door (the
                # chat, the Study row): still the recordings' answer, never a home-menu choice
                return Reply(_t("rec_nothing_waits", {"lang": lang} if lang else {}))
            return None
    return handle(urn, cmd, step=step, lang=lang)


def _is_recordings_line(cmd: Optional[Command], step: str, media: bool) -> bool:
    """Whether a line belongs to the recordings whatever the store says: a recording, a command,
    or a bare number answering the recordings' own question. Anything else goes on as before."""
    if media:
        return True
    if cmd is None:
        return False
    return cmd.verb != "number" or step.startswith("rec_")


# ── The doors ──────────────────────────────────────────────────────────────────


def dialog_turn(urn: str, text: str, step: str, args: dict) -> Optional[Reply]:
    """The directory line asks here first, for every message: the operator's recording is kept,
    his recordings command (or the reply placing a waiting recording) answered. None leaves the
    message to the directory menu as before. Anyone else's message returns None at once: their
    attachments are neither read nor logged.

    `urn` is the request's authenticated identity (authenticated_urn), never the body's. A
    failure answers with the error only for what is the recordings' (a recording, a command, the
    answer to "which part?"); any other line goes on to the menu and the router as before."""
    if not is_operator(urn):
        return None
    attachments = args.get("attachments")
    media, cmd = False, None
    try:
        media = bool(attachments) and bool(media_attachments(attachments))
        if media:
            return intake(urn, attachments, text=text, msg_id=str(args.get("msg_id") or ""),
                          msg_uuid=str(args.get("msg_uuid") or ""), received_on=str(args.get("received_on") or ""),
                          lang=args.get("lang"))
        if attachments and attachments != "[]":
            return None   # an image or a sheet, its caption included, goes on as before
        cmd = parse(text)
        return command_reply(urn, text, step=step, lang=args.get("lang"))
    except Exception as e:  # noqa: BLE001 - a failure here must not become the line's "directory unavailable"
        logger.exception(f"[recordings] dialog turn failed: {type(e).__name__}: {e}")
        if _is_recordings_line(cmd, step, media):
            return Reply(_t("error", args))
        return None


# A TalkPrep list's model fallback sends "<urn>: <text>", which the chat parser leaves as it is.
_URN_LEAD = re.compile(r"^\s*(?:tel|whatsapp|telegram|mailto):[^\s:]+:\s*")


def chat_reply(user_id: str, text: str) -> Optional[str]:
    """The chat path's deterministic answer to an operator's recordings command, before the
    router and any model; None when the line is not one. A bare number is never taken here, and
    a line that is not a command never reaches the store, so a store that fails costs the
    recordings commands alone."""
    if not is_operator(user_id):
        return None
    line = _URN_LEAD.sub("", text or "", count=1)
    try:
        cmd = parse(line)
    except Exception as e:  # noqa: BLE001 - never: the parser is plain Python; the chat goes on regardless
        logger.exception(f"[recordings] chat parse failed: {type(e).__name__}: {e}")
        return None
    if cmd is None or cmd.verb == "number":
        return None
    try:
        reply = command_reply(user_id, line, numbers=False)
    except Exception as e:  # noqa: BLE001
        logger.exception(f"[recordings] chat command failed: {type(e).__name__}: {e}")
        return _t("error", None)
    return reply.text if reply is not None and reply.text else None


# ── Tools (toolset "recordings": operator only, checked again here) ────────────


def _refused(args) -> str:
    return _t("rec_not_yours", args)


def recording_intake(args: dict, **kwargs) -> str:
    """A recording sent while a TalkPrep list waited (the flows' attachment branch)."""
    urn = _caller(args, kwargs)
    if not is_operator(urn):
        return _refused(args)
    reply = intake(urn, args.get("attachments"), text=str(args.get("text") or ""), msg_id=str(args.get("msg_id") or ""),
                   msg_uuid=str(args.get("msg_uuid") or ""), received_on=str(args.get("received_on") or ""),
                   lang=args.get("lang"))
    return reply.text if reply is not None else _t("rec_no_media", args)


def recording_command(args: dict, **kwargs) -> str:
    """One recordings command, as typed."""
    urn = _caller(args, kwargs)
    if not is_operator(urn):
        return _refused(args)
    reply = command_reply(urn, str(args.get("text") or ""), lang=args.get("lang"))
    return reply.text if reply is not None and reply.text else _t("rec_help", args)


def recording_list(args: dict, **kwargs) -> str:
    """The recordings, for the TalkPrep Study row: the talk and part when named."""
    urn = _caller(args, kwargs)
    if not is_operator(urn):
        return _refused(args)
    words = " ".join(str(args.get(k) or "").strip() for k in ("talk", "part") if args.get(k))
    spec = SlotSpec()
    if words:
        cmd = parse(f"rekodman {words}") or parse(f"rekodman pati {words}") or parse(f"rekodman diskou {words}")
        if cmd is None:
            return _t("rec_help", args)
        spec = cmd.slot
    reply = handle(urn, Command("list", slot=spec), lang=args.get("lang"))
    text = reply.text
    if text and text != _t("rec_none", args):
        text += "\n\n" + _t("rec_list_hint", args)
    return text


def recording_play(args: dict, **kwargs) -> str:
    """Play what the Study row's question was answered with: '2', 'pati 2 take 3', 'liv 1 jou 1'."""
    urn = _caller(args, kwargs)
    if not is_operator(urn):
        return _refused(args)
    words = str(args.get("part") or args.get("text") or "").strip()
    if not words:
        return _t("rec_which_part", args)
    if words.isdigit():
        words = f"pati {words}"
    cmd = parse(words)
    if cmd is None or cmd.verb in ("slot", "number"):
        cmd = parse(f"koute {words}")
    if cmd is None:
        return _t("rec_help", args)
    return handle(urn, cmd, lang=args.get("lang")).text or _t("rec_help", args)


TOOLS = ("recording_intake", "recording_command", "recording_list", "recording_play")
