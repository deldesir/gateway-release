"""
Deck wake: the textbook and the fresh cases wake once the brochure's index is learned.

The brochure's index (its study points by number: the th deck, awake from the start) comes first;
the textbook's studies (be, tagged by the brochure point each one serves) and the fresh cases
(thx, short scenes, in English only) sleep until the index holds. Every day this job asks
jwlinker's client tool, after a normal sync, how the index's number cards stand in the owner's
language:

    jwlinker anki status --tag jwl::th --lang ht --kind th_number

and once every one of them has left learning with an interval of at least a week (new 0,
learning 0, interval_min >= 7, from a copy that synced) it wakes the textbook in that language
(`activate --tag jwl::be --lang ht`) and the cases (`activate --tag jwl::thx --lang en`), each
once. What woke is written in the gateway's data dir (DECK_WAKE_STATE_FILE, default
data/deck_wake_state.json; the nightly backup takes every *_state.json), keyed by deck and
language; a deck that did not wake is tried again the next day. Then one plain sentence to the
owner (notify_admin, in his reply language) says what woke and where it is in Anki; a sentence
that could not be delivered is sent again the next day, without waking anything twice.

The language is the owner's deck language: ANKI_DECK_LANG, else TALK_SYNC_LANGUAGE (the language
his talks are prepared in), else Kreyòl. The client's `--tag` takes one tag, so the language goes
as `--lang`, which the client adds to its query (see the deck notes in talkprep).

Silent every day but the one it wakes something; no snooze (it speaks once). A box without the
tool or its credentials has nothing to wake (a warning, exit 0). A status the tool cannot give,
a wake it refuses, or a sentence that did not go exits 1, so the unit's OnFailure says so.

Schedule: daily. The timer is an entry of the iiab ai-gateway role's ai_gateway_jobs
(roles/ai-gateway/defaults/main.yml), which renders ai-gateway-deckwake.service and .timer:

    deckwake:
      description: Daily deck wake (the textbook and the cases, once the brochure's index is learned)
      module: app.jobs.deck_wake
      on_calendar:
        - '*-*-* 01:45:00 America/Port-au-Prince'
      timer_description: Timer for the daily deck wake

01:45 keeps clear of the nightly backup (02:30) and of the talk sync (03:45, whose preparations
wake talk decks): the client tool holds a lock it does not wait for, and the new cards are there
for the morning.

Run: /opt/iiab/ai-gateway/.venv/bin/python -m app.jobs.deck_wake
"""

import json
import os
import sys
from datetime import date

from loguru import logger

INTERVAL_DAYS = 7                       # every number card's interval: at least a week
INDEX_TAG, INDEX_KIND = "jwl::th", "th_number"
# The decks that wait for the index: (key, tag, language; None = the owner's).
DECKS = (("be", "jwl::be", None), ("thx", "jwl::thx::set1", "en"))
# The second set of cases waits for the first: once every card of set 1 is mature (an interval of
# three weeks or more, none new, none learning), set 2 wakes, so the scenes he knows by heart give
# way to scenes he has not met.
SET1_TAG, SET2_TAG, MATURE_DAYS = "jwl::thx::set1", "jwl::thx::set2", 21
# Where they are in Anki: jwlinker's deck names, JW Study::<language>::<family label>.
_DECK_LANGUAGE = {"ht": "Kreyòl", "en": "English", "fr": "Français", "es": "Español"}
_FAMILY = {"be": "be", "thx": "th · cases", "thx2": "th · cases"}


def _die(msg: str) -> None:
    logger.error(f"Deck wake ABORTED: {msg}")
    sys.exit(1)


def _state_file() -> str:
    return os.getenv("DECK_WAKE_STATE_FILE") or os.path.join(
        os.getenv("GATEWAY_DATA_DIR") or "/opt/iiab/ai-gateway/data", "deck_wake_state.json")


def _load() -> dict:
    try:
        with open(_state_file(), encoding="utf-8") as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        # an unreadable record must not wake anything twice
        _die(f"{_state_file()} cannot be read: {e}")
        return {}


def _save(state: dict) -> None:
    path = _state_file()
    tmp = f"{path}.tmp"
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError as e:
        _die(f"{path} cannot be written: {e}")


def owner_lang() -> str:
    from app.graph.tools.talkprep import anki_lang

    return anki_lang(os.getenv("ANKI_DECK_LANG") or os.getenv("TALK_SYNC_LANGUAGE") or "ht", "deck wake")


def learned(report, days: int) -> bool:
    """Every card has left learning with an interval of at least `days`, on a copy that synced."""
    if not isinstance(report, dict) or report.get("exit_code", 0) != 0 or report.get("synced") is not True:
        return False
    try:
        return (int(report.get("cards") or 0) > 0 and int(report["new"]) == 0 and int(report["learning"]) == 0
                and report.get("interval_min") is not None and float(report["interval_min"]) >= days)
    except (KeyError, TypeError, ValueError):
        return False


def index_learned(report) -> bool:
    """Every number card has left learning with an interval of at least a week, on a copy that
    synced: some cards, none new, none learning, interval_min >= 7."""
    if not isinstance(report, dict) or report.get("exit_code", 0) != 0 or report.get("synced") is not True:
        return False
    try:
        return (int(report.get("cards") or 0) > 0 and int(report["new"]) == 0 and int(report["learning"]) == 0
                and report.get("interval_min") is not None and float(report["interval_min"]) >= INTERVAL_DAYS)
    except (KeyError, TypeError, ValueError):
        return False


def deck_place(key: str, lang: str) -> str:
    """Where a woken deck is, as Anki lists it."""
    return f"JW Study › {_DECK_LANGUAGE.get(lang, lang)} › {_FAMILY.get(key, key)}"


def sentence(places: dict) -> str:
    """The one sentence to the owner: what woke ({"be": place, "thx": place}) and where."""
    from app.graph.tools.talkprep_text import t

    be, cases = places.get("be"), places.get("thx")
    if places.get("thx2") and not (be or cases):
        return t("deck_woke_cases2", None, cases=places["thx2"])
    if be and cases:
        return t("deck_woke_both", None, be=be, cases=cases)
    if be:
        return t("deck_woke_be", None, be=be)
    return t("deck_woke_cases", None, cases=cases)


def _wake(state: dict, lang: str, todo: list) -> list[str]:
    """Ask how the index stands; once it is learned, wake each deck still asleep and record it.
    Returns what failed: a status the client could not give, or a wake it refused (both are tried
    again tomorrow)."""
    from app.graph.tools import talkprep as tp

    if not tp.deck_tool_ready():
        logger.warning("Deck wake: the jwlinker command or the Anki client credentials are not here; nothing to wake")
        return []
    status = tp.run_tag_command("status", INDEX_TAG, lang, "--kind", INDEX_KIND)
    if not status or status.get("exit_code") != 0 or "cards" not in status:
        return [f"the status of the index ({lang}): {status}"]
    numbers = ", ".join(f"{k} {status.get(k)}" for k in ("cards", "new", "learning", "young", "mature", "interval_min"))
    if status.get("synced") is not True:
        logger.info(f"Deck wake: the client did not sync; the index ({lang}) is judged another day ({numbers})")
        return []
    if not index_learned(status):
        logger.info(f"Deck wake: the index ({lang}) is not learned yet ({numbers})")
        return []
    logger.info(f"Deck wake: the index ({lang}) is learned ({numbers}); waking {', '.join(k for k, _, _ in todo)}")
    failed = []
    for key, tag, deck_lang in todo:
        report = tp.run_tag_command("activate", tag, deck_lang)
        if not report or report.get("exit_code") != 0:
            failed.append(f"{tag} ({deck_lang}): {report}")
            continue
        state[f"{key}:{deck_lang}"] = {"woke_on": date.today().isoformat(), "tag": tag, "lang": deck_lang,
                                       "unsuspended": int(report.get("unsuspended") or 0), "told": False}
        _save(state)
        logger.info(f"Deck wake: {tag} ({deck_lang}) woke: {report.get('unsuspended', 0)} card(s)")
    return failed


def _wake_set2(state: dict) -> list[str]:
    """Once the first set of cases is mature, wake the second, once."""
    from app.graph.tools import talkprep as tp

    if "thx:en" not in state or "thx2:en" in state or not tp.deck_tool_ready():
        return []
    if state["thx:en"].get("woke_on") == date.today().isoformat():
        return []                                      # woke tonight: nothing can be mature yet
    status = tp.run_tag_command("status", SET1_TAG, "en")
    if not status or status.get("exit_code") != 0 or "cards" not in status:
        return [f"the status of the first cases: {status}"]
    if not learned(status, MATURE_DAYS):
        logger.info(f"Deck wake: the first cases are not mature yet (interval_min {status.get('interval_min')})")
        return []
    report = tp.run_tag_command("activate", SET2_TAG, "en")
    if not report or report.get("exit_code") != 0:
        return [f"{SET2_TAG} (en): {report}"]
    state["thx2:en"] = {"woke_on": date.today().isoformat(), "tag": SET2_TAG, "lang": "en",
                        "unsuspended": int(report.get("unsuspended") or 0), "told": False}
    _save(state)
    logger.info(f"Deck wake: {SET2_TAG} (en) woke: {report.get('unsuspended', 0)} card(s)")
    return []


def main() -> None:
    state = _load()
    lang = owner_lang()
    todo = [(key, tag, deck_lang or lang) for key, tag, deck_lang in DECKS
            if f"{key}:{deck_lang or lang}" not in state]
    failed = _wake(state, lang, todo) if todo else []
    failed += _wake_set2(state)

    untold = {k: v for k, v in state.items() if isinstance(v, dict) and not v.get("told", True)}
    if untold:
        from app.graph.tools.email import notify_admin
        from app.graph.tools.talkprep_text import t

        places = {k.split(":")[0]: deck_place(k.split(":")[0], v.get("lang") or lang) for k, v in untold.items()}
        if not notify_admin(t("deck_woke_subject", None), sentence(places)):
            _die("the decks woke, but the owner could not be told; the sentence goes again tomorrow")
        for v in untold.values():
            v["told"] = True
        _save(state)
        logger.info(f"Deck wake: the owner is told ({', '.join(places)})")
    elif not todo and "thx2:en" in state:
        logger.info("Deck wake: the textbook and both sets of cases woke already; nothing to do")

    if failed:
        _die("the client failed: " + "; ".join(failed))


if __name__ == "__main__":
    main()
