"""
TalkPrep Hermes tools — full 6-stage workflow exposed to the gateway agent.

All blocking I/O is wrapped in asyncio.to_thread() so the async event loop
is never blocked even when talkmaster calls SQLite or runs LLM chains.
"""

import threading
import asyncio
import json
import os
from typing import Optional

import httpx

from app.logger import setup_logger
from app.graph.tools import _talk_context as _tctx
from app.graph.tools.talkprep_text import t as _t, publication_name as _pub_name, language_name as _lang_name, lang_of as _lang_of

logger = setup_logger().bind(name="tool.talkprep")

# Configurable jwlinker DB path (#8)
JWLINKER_DB_PATH: Optional[str] = os.getenv("JWLINKER_DB_PATH") or None


def _siyuan_doc_url(doc_id: str) -> str:
    """Build a clickable SiYuan URL for a document ID."""
    base = os.getenv("SIYUAN_PUBLIC_URL", "http://localhost:6806")
    return f"{base}/stage/build/desktop/?id={doc_id}"


# ── Helpers ─────────────────────────────────────────────────────────

_tm_db_ready = False


def _get_talkmaster_session():
    """Open a talkmaster DB session (sync — call from thread).

    Once per process, brings the store up to the current schema and seeds the standard: the
    teaching brochure's twenty study points, with the textbook's points under them.
    """
    from talkmaster.config import get_settings
    from talkmaster.database import ensure_schema, get_engine, get_session
    global _tm_db_ready
    settings = get_settings()
    engine = get_engine(settings.db_path)
    if not _tm_db_ready:
        ensure_schema(engine)
        _tm_db_ready = True
    return get_session(engine), engine


# ── Talk identity: users speak in JW talk numbers, never internal IDs ─
#
# The talk the operator knows as "No 50" is stored with a name like
# "50. Fason pou nou pran bon desizyon" and an unrelated internal row id.
# Nobody should have to learn the row id — `use talk 50` must Just Work.

import re as _re


def _jw_number(name: str) -> Optional[str]:
    """The leading number in a talk name ('50. Fason...' → '50'), or None."""
    m = _re.match(r"\s*(?:no\.?\s*)?(\d+)\b", (name or "").strip(), _re.IGNORECASE)
    return m.group(1) if m else None


def talk_handle(talk) -> str:
    """The stable, human-facing handle for a talk — its JW number if it has
    one, else the internal id. This is what we print and what `use talk`
    accepts, so the two always agree."""
    return _jw_number(talk.name) or str(talk.id)


def _clean_title(name: str) -> str:
    """Talk name without the leading 'NN. ' number prefix, for display."""
    return _re.sub(r"^\s*(?:no\.?\s*)?\d+[.\)]?\s*", "", (name or "").strip())


def _disambiguation(talks, query: str) -> str:
    """List the candidates so each offers a selector that uniquely resolves.

    A JW number can repeat across languages (talk 102 in Creole and French),
    so the handle alone can't disambiguate — for those rows fall back to the
    unique internal id, which `_resolve_talk` accepts once the ambiguous JW
    number has been ruled out.
    """
    handles = [talk_handle(t) for t in talks]
    lines = [_t("disambiguation", None, query=query)]
    for t, h in zip(talks, handles):
        selector = h if handles.count(h) == 1 else str(t.id)
        lines.append(_t("disambiguation_line", None, selector=selector, title=_clean_title(t.name)))
    return "\n".join(lines)


def _resolve_talk(session, query):
    """Resolve whatever the user typed to a Talk row.

    Priority: revision code → JW talk number → internal id → name substring.
    Returns (talk, None) on a unique hit, or (None, message) when nothing
    matches or the match is ambiguous (message is user-facing, may be None).
    """
    from talkmaster.database import Revision, Talk

    q = str(query or "").strip()
    if not q:
        return None, None
    talks = session.query(Talk).all()

    # 1. exact revision code (e.g. 's34-50-w2026-07-06') → its talk
    rev = session.query(Revision).filter(Revision.version_name == q).first()
    if rev:
        t = next((x for x in talks if x.id == rev.talk_id), None)
        if t:
            return t, None

    # 2. JW talk number — the number the operator actually sees everywhere
    if q.isdigit():
        by_num = [t for t in talks if _jw_number(t.name) == q]
        if len(by_num) == 1:
            return by_num[0], None
        if len(by_num) > 1:
            return None, _disambiguation(by_num, q)
        # 3. only if no JW number matches, treat it as an internal id
        by_id = next((t for t in talks if t.id == int(q)), None)
        if by_id:
            return by_id, None

    # 4. name substring (case-insensitive)
    ql = q.lower()
    by_name = [t for t in talks if ql in (t.name or "").lower()]
    if len(by_name) == 1:
        return by_name[0], None
    if len(by_name) > 1:
        return None, _disambiguation(by_name, q)

    return None, None


def _unique_version_name(session, talk, requested: str) -> str:
    """A globally-unique revision name that stays human-readable.

    Prefer exactly what the speaker asked for; if that name is already taken
    by another talk (the column is globally unique), prefix the talk number,
    then add a numeric suffix as a last resort.
    """
    from talkmaster.database import Revision

    requested = (requested or "v1").strip().replace(" ", "-") or "v1"
    handle = talk_handle(talk)

    def free(name: str) -> bool:
        return not session.query(Revision).filter_by(version_name=name).first()

    for cand in (requested, f"{handle}-{requested}"):
        if free(cand):
            return cand
    i = 2
    while True:
        cand = f"{handle}-{requested}-{i}"
        if free(cand):
            return cand
        i += 1


def _draft_progress(session, revision):
    """(drafted, total) sections for a revision, by the speaker's own drafts.

    'Drafted' is the same authoritative signal the morning nudge uses: a
    non-empty ✍️ draft in the section's SiYuan canvas. Returns drafted=None
    if SiYuan can't be reached, so callers degrade gracefully instead of
    crashing (the old code queried a non-existent `content_is_developed`
    column and blew up).
    """
    from talkmaster.database import StructureNode
    total = (
        session.query(StructureNode)
        .filter_by(revision_id=revision.id, node_type="section")
        .count()
    )
    try:
        from talkmaster.repositories import get_root_node_for_revision
        from talkmaster.siyuan.api import SiYuanAPI
        from talkmaster.siyuan.generation import _extract_speaker_draft

        root = get_root_node_for_revision(session, revision.id)
        if not root:
            return 0, total
        sections = [n for n in root.children if n.node_type == "section"]
        drafted = 0
        with SiYuanAPI() as siyuan:
            for node in sections:
                if not node.siyuan_doc_id:
                    continue
                canvas = siyuan.get_doc_content_markdown(node.siyuan_doc_id) or ""
                if _extract_speaker_draft(canvas):
                    drafted += 1
        return drafted, total
    except Exception as e:
        logger.warning(f"_draft_progress: SiYuan unavailable ({e})")
        return None, total


# ── Stage Gates (deterministic, zero AI) ─────────────────────────────

CUE_RECORD_TITLE = "(coaching cues)"   # rows the old cue tool wrote; they were advice, never a rehearsal


def _gate_talk_exists(session, talk_id: int) -> str | None:
    """Gate: talk must exist. Return error string or None."""
    from talkmaster.database import Talk
    if not session.query(Talk).filter_by(id=talk_id).first():
        return _t("gate_talk_missing", None)
    return None


def _gate_revision_exists(session, revision_name: str) -> str | None:
    """Gate: revision must exist. Return error string or None."""
    from talkmaster.database import Revision
    if not session.query(Revision).filter_by(version_name=revision_name).first():
        return _t("gate_revision_missing", None, name=revision_name)
    return None


def _gate_section_developed(session, revision_name: str) -> str | None:
    """Gate: the speaker must have drafted at least one section before we
    evaluate (evaluation scores the speaker's own drafts)."""
    from talkmaster.database import Revision
    rev = session.query(Revision).filter_by(version_name=revision_name).first()
    if not rev:
        return _gate_revision_exists(session, revision_name)
    drafted, _total = _draft_progress(session, rev)
    if drafted == 0:
        return _t("gate_no_draft", None, name=revision_name)
    return None


def _gate_evaluation_done(session, revision_name: str) -> str | None:
    """Gate: evaluation must have been run before rehearsal/export."""
    from talkmaster.database import Revision, EvaluationScore
    rev = session.query(Revision).filter_by(version_name=revision_name).first()
    if not rev:
        return _gate_revision_exists(session, revision_name)
    # The speaker's own ratings are not an evaluation; only the assistant's scores open this gate.
    count = (session.query(EvaluationScore).filter_by(revision_id=rev.id)
             .filter((EvaluationScore.source.is_(None)) | (EvaluationScore.source != "self")).count())
    if count == 0:
        return _t("gate_no_eval", None, name=revision_name)
    return None


def _gate_rehearsal_done(session, revision_name: str) -> str | None:
    """Gate: at least one rehearsal session must exist before export."""
    from talkmaster.database import Revision, RehearsalRecord
    rev = session.query(Revision).filter_by(version_name=revision_name).first()
    if not rev:
        return _gate_revision_exists(session, revision_name)
    count = (session.query(RehearsalRecord).filter_by(revision_id=rev.id)
             .filter(RehearsalRecord.section_title != CUE_RECORD_TITLE)
             .filter((RehearsalRecord.kind.is_(None)) | (RehearsalRecord.kind != "cue")).count())
    if count == 0:
        return _t("gate_no_rehearsal", None)
    return None


# ── Stage 0: Status & Help ───────────────────────────────────────────

def get_talkprep_help(args: dict, **kwargs) -> str:
    """Return an onboarding guide for new TalkPrep users.

    Returns:
        A formatted guide explaining available commands and workflow stages.
    """
    return _t("help", args)


def talkmaster_status(args: dict, **kwargs) -> str:
    """Check the current talkmaster status: imported talks, revisions.

    Returns:
        A summary table of imported talks and their revisions.
    """
    def _sync():
        from talkmaster.database import Revision, StructureNode, Talk
        from app.graph.tools import _talk_context as ctx
        session, engine = _get_talkmaster_session()
        try:
            talks = session.query(Talk).all()
            if not talks:
                return _t("no_talks", args)
            active_id = ctx.get(args.get("user_id")).get("talk_id")
            lines = [_t("status_title", args)]
            for t in talks:
                handle = talk_handle(t)
                marker = _t("active_mark", args) if t.id == active_id else ""
                lines.append(_t("status_talk", args, handle=handle, title=_clean_title(t.name), active=marker))
                revs = session.query(Revision).filter_by(talk_id=t.id).all()
                if not revs:
                    lines.append(_t("status_no_revision", args))
                for r in revs:
                    drafted, total = _draft_progress(session, r)
                    thread = _t("thread_set", args) if r.golden_thread else _t("thread_missing", args)
                    if drafted is None:
                        prog = _t("prog_sections", args, total=total)
                    else:
                        prog = _t("prog_drafted", args, drafted=drafted, total=total)
                    lines.append(_t("status_rev", args, name=r.version_name, thread=thread, prog=prog))
            lines.append(_t("status_next", args, handle=talk_handle(talks[0])))
            return "\n".join(lines)
        finally:
            session.close()
            engine.dispose()

    try:
        return _sync()
    except Exception as e:
        logger.error(f"talkmaster_status failed: {e}")
        return _t("error", args)


def select_active_talk(args: dict, **kwargs) -> str:
    # Accept the reference under any of the names the callers use: the rive
    # positional arg maps to `talk_id`, humans may also say `talk`/`query`.
    query = (
        args.get("talk_id") or args.get("talk")
        or args.get("query") or args.get("reference") or ""
    )
    user_id = args.get("user_id")

    """Select the talk to work on. Accepts the JW talk number you see
    everywhere ('50'), a revision code, or part of the talk's name \u2014 never
    an internal ID. The choice is remembered server-side for this person, so
    every later step (create revision, develop section\u2026) knows the talk.

    Args:
        talk_id: What the user typed \u2014 a JW number, revision code, or name.

    Returns:
        Confirmation with the talk name and its revisions.
    """
    if not str(query).strip():
        return _t("select_which", args)

    def _sync():
        from talkmaster.database import Revision
        from app.graph.tools import _talk_context as ctx
        session, engine = _get_talkmaster_session()
        try:
            talk, msg = _resolve_talk(session, query)
            if not talk:
                return msg or _t("select_unknown", args, query=query)
            ctx.set_talk(user_id, talk.id)
            revs = session.query(Revision).filter_by(talk_id=talk.id).all()
            handle = talk_handle(talk)
            if revs:
                rev_lines = "\n".join(
                    _t("select_rev_line", args, name=r.version_name,
                       thread=_t("select_thread_mark", args) if r.golden_thread else "")
                    for r in revs
                )
                # A single revision is the obvious one to work on \u2014 adopt it.
                if len(revs) == 1:
                    ctx.set_revision(user_id, revs[0].version_name)
                rev_block = "\n" + _t("select_revisions", args) + "\n" + rev_lines
                nxt = _t("select_next_with_revs", args)
            else:
                rev_block = "\n" + _t("select_no_revisions", args)
                nxt = _t("select_next_no_revs", args)
            return _t("select_ok", args, handle=handle, title=_clean_title(talk.name)) + rev_block + "\n\n" + nxt
        finally:
            session.close()
            engine.dispose()

    try:
        return _sync()
    except Exception as e:
        logger.error(f"select_active_talk failed: {e}")
        return _t("error", args)


def active_talk(args: dict, **kwargs) -> str:
    """The talk this person works on, as one line (its number and title), or nothing when no
    talk is chosen. The menus ask for a talk only when this is empty."""

    def _sync():
        from talkmaster.database import Talk

        talk_id = _tctx.active_talk_id(args)
        if not talk_id:
            return ""
        session, engine = _get_talkmaster_session()
        try:
            talk = session.get(Talk, talk_id)
            if not talk:
                return ""
            return _t("active_line", args, handle=talk_handle(talk), title=_clean_title(talk.name))
        finally:
            session.close()
            engine.dispose()

    try:
        return _sync()
    except Exception as e:
        logger.error(f"active_talk failed: {e}")
        return ""


# ── Stage 1: Import ──────────────────────────────────────────────────

def list_publications(args: dict, **kwargs) -> str:
    """List all available JW publications in the jwlinker database.

    Returns:
        A formatted list of publications with codes and topic counts.
    """
    def _sync():
        from talkmaster.bridge import list_jwlinker_publications
        pubs = list_jwlinker_publications(JWLINKER_DB_PATH)
        if not pubs:
            return _t("pubs_none", args)
        # One line per publication, its languages named, not numbered.
        by_code: dict = {}
        for p in pubs:
            entry = by_code.setdefault(p["code"], {"langs": [], "topics": 0})
            entry["langs"].append(_lang_name(p["language"], args))
            entry["topics"] = max(entry["topics"], p["topic_count"])
        lines = [_t("pub_line", args, name=_pub_name(code, args), langs=", ".join(e["langs"]), topics=e["topics"])
                 for code, e in sorted(by_code.items())]
        return _t("pubs_title", args) + "\n" + "\n".join(lines)

    try:
        return _sync()
    except Exception as e:
        logger.error(f"list_publications failed: {e}")
        return _t("error", args)


def list_topics(args: dict, **kwargs) -> str:
    pub_code = args.get("pub_code")
    active_pub = args.get("active_pub")

    """List all topics (talk outlines) for a given publication code.

    Args:
        pub_code: Publication code, e.g. 's-34', 'lmd', 'scl'.
        active_pub: Auto-injected from context (not user-facing).

    Returns:
        Formatted list of available topics with categories.
    """
    # Fall back to the user's remembered publication if none was given.
    effective_pub = pub_code.strip() if pub_code and pub_code.strip() else (
        _tctx.active_pub(args) or "")
    if not effective_pub:
        return _t("topics_need_pub", args)

    def _sync():
        from talkmaster.bridge import list_jwlinker_topics
        topics = list_jwlinker_topics(effective_pub, db_path=JWLINKER_DB_PATH)
        if not topics:
            return _t("topics_none", args, pub=_pub_name(effective_pub, args))
        _tctx.set_pub(args.get("user_id"), effective_pub)
        lines = [_t("topic_line", args, name=t["name"], category=t["category"]) for t in topics[:30]]
        suffix = _t("topics_more", args, n=len(topics)) if len(topics) > 30 else ""
        return (_t("topics_title", args, pub=_pub_name(effective_pub, args)) + "\n" + "\n".join(lines)
                + suffix + _t("topics_next", args))

    try:
        return _sync()
    except Exception as e:
        logger.error(f"list_topics failed: {e}")
        return _t("error", args)


def import_talk(args: dict, **kwargs) -> str:
    topic_query = args.get("topic_query")
    pub_code_arg = args.get("pub_code")
    active_pub = args.get("active_pub")

    """Import a talk outline from a JW Library publication into talkmaster.

    Args:
        pub_code: Publication code (e.g. 's-34').
        topic_query: Topic name or number to search for.
            Can be the full topic name, a partial match, or "No 26"-style.
            The pub_code is auto-inferred from the last listed/uploaded publication.
        active_pub: Auto-injected from context (not user-facing).

    Returns:
        Confirmation with imported talk details and its new ID.
    """
    def _sync():
        from talkmaster.bridge import import_from_jwlinker, save_imported_talk

        pub_code = pub_code_arg or _tctx.active_pub(args) or ""
        if not pub_code:
            return _t("import_no_pub", args)

        # Use the entire topic_query as the topic name search
        theme = topic_query  # default theme = topic name
        talk = import_from_jwlinker(
            pub_code=pub_code,
            topic_name=topic_query,
            talk_theme=theme,
            language="en",
            jwlinker_db_path=JWLINKER_DB_PATH,
        )
        talk_id = save_imported_talk(talk)
        sections = len(talk.outline)
        points = sum(len(s.discussion_points) for s in talk.outline)
        # Auto-select the freshly imported talk so the next step just works.
        _tctx.set_talk(args.get("user_id"), talk_id)
        _tctx.set_pub(args.get("user_id"), pub_code)
        name = talk.talk_metadata.name
        handle = _jw_number(name) or str(talk_id)
        return _t("import_ok", args, handle=handle, title=_clean_title(name), sections=sections, points=points)

    try:
        return _sync()
    except Exception as e:
        logger.error(f"import_talk failed: {e}")
        return _t("error", args)


# ── Stage 2: Revision ────────────────────────────────────────────────

def create_revision(args: dict, **kwargs) -> str:
    requested_name = (args.get("version_name") or "").strip() or "v1"
    audience_description = args.get("audience_description", "General congregation audience")
    language = (args.get("language") or "ht").strip().lower()[:2]
    user_id = args.get("user_id")
    """Create a new revision of a talk with an audience persona and golden thread.

    Args:
        version_name: Unique name for this revision (e.g., 'v1', 'young-adults').
        audience_description: Description of the target audience.

    Returns:
        Confirmation with revision details and next steps.
    """
    from app.graph.tools import _talk_context as ctx
    # Which talk? Server-side memory (set by `use talk`), header override honored.
    talk_id = ctx.active_talk_id(args)
    if talk_id is None:
        return _t("rev_which_talk", args)

    def _sync():
        from talkmaster.database import (
            Talk, Revision, AudiencePersona, create_structure_nodes_from_outline,
        )
        from talkmaster.outline_parser import parse_talk_outline_from_string
        from talkmaster.siyuan.structure import create_siyuan_structure

        session, engine = _get_talkmaster_session()
        try:
            gate = _gate_talk_exists(session, talk_id)
            if gate:
                return gate

            talk = session.query(Talk).filter_by(id=talk_id).first()
            # version_name is globally unique in the schema, but a speaker
            # naturally types "v1" for every talk. Keep the friendly name when
            # it's free; otherwise namespace it with the talk number so
            # `create revision v1` never collides across talks.
            same_talk = session.query(Revision).filter_by(
                talk_id=talk_id, version_name=requested_name
            ).first()
            if same_talk:
                return _t("rev_exists", args, name=requested_name)
            version_name = _unique_version_name(session, talk, requested_name)
            persona_name = version_name
            persona = session.query(AudiencePersona).filter_by(name=persona_name).first()
            if not persona:
                persona = AudiencePersona(
                    name=persona_name,
                    description=audience_description,
                )
                session.add(persona)
                session.flush()

            from talkmaster import loop, standard
            revision = Revision(
                talk_id=talk_id,
                version_name=version_name,
                persona_id=persona.id,
                language=language,
                notebook_id=os.getenv("SIYUAN_NOTEBOOK_ID", ""),
                delivery_date=loop.parse_date(args.get("delivery_date")),  # the Sunday, when the start knows it
                status=loop.PREPARING,
                rubric_version=standard.version(),
            )
            session.add(revision)
            session.commit()

            # Build the full coaching workspace: structure nodes + SiYuan
            # canvases (with the '\u270d\ufe0f My Draft' scaffold). Without this the
            # draft \u2192 challenge \u2192 assemble workflow has nowhere to live.
            # SiYuan is a local service that can be briefly down; if it is, we
            # keep the revision (already committed) and tell the user the
            # canvases are pending rather than erroring out and orphaning it.
            talk_model = parse_talk_outline_from_string(talk.outline_json)
            canvas_note = ""
            if talk_model:
                try:
                    create_structure_nodes_from_outline(session, revision, talk_model)
                    root_doc_id = create_siyuan_structure(revision, talk_model, session)
                    session.commit()
                    if root_doc_id:
                        canvas_note = _t("rev_canvases_ready", args, url=_siyuan_doc_url(root_doc_id))
                except Exception as canvas_err:
                    session.rollback()
                    logger.warning(
                        f"create_revision: canvases deferred for "
                        f"'{version_name}': {canvas_err}"
                    )
                    canvas_note = _t("rev_canvases_deferred", args)

            # The preparation exists: the recordings made before it join it, and its talk's deck is
            # switched on (talkmaster.hooks; loop.prepare, the gateway's other prepare path, calls
            # the same). The revision is committed: an engine without hooks, or a hook that breaks,
            # must not turn the reply into a failure.
            try:
                from talkmaster import hooks

                hooks.on_revision_created(revision)
            except Exception as hook_err:  # noqa: BLE001
                logger.warning(f"create_revision: revision hooks skipped for '{version_name}': {hook_err}")
            ctx.set_revision(user_id, version_name)
            return _t("rev_created", args, name=version_name, handle=talk_handle(talk),
                      title=_clean_title(talk.name), audience=audience_description, note=canvas_note)
        finally:
            session.close()
            engine.dispose()

    try:
        return _sync()
    except Exception as e:
        logger.error(f"create_revision failed: {e}")
        return _t("error", args)


# ── Stage 3: Speaker draft + coaching ────────────────────────────────

def challenge_section(args: dict, **kwargs) -> str:
    section_title = args.get("section_title")
    active_revision = args.get("active_revision")

    """Socratic coaching on the SPEAKER'S OWN draft (the primary workflow).

    Never writes prose: names the study points weak in the draft, asks
    questions the speaker must answer in writing, and issues out-loud
    speaking challenges. Requires the speaker's draft in the canvas.

    Args:
        section_title: Title of the section to challenge.
        active_revision: Auto-injected from context (not user-facing).

    Returns:
        The challenge report (also appended to the section canvas).
    """
    revision_name = _tctx.active_revision(args) or ""
    if not revision_name:
        return _t("no_active_revision", args)

    def _sync():
        from talkmaster.siyuan import generation
        session, engine = _get_talkmaster_session()
        try:
            gate = _gate_revision_exists(session, revision_name)
            if gate:
                return gate
            from talkmaster.database import Revision
            rev = session.query(Revision).filter_by(version_name=revision_name).first()
            if not (rev.golden_thread or "").strip():
                # The challenge compares the draft with the speaker's one line; without it there is nothing to compare.
                return _t("thread_ask", args)
            report = generation.challenge_section(
                version_name=revision_name,
                db=session,
                section_title=section_title,
            )
            # The part last challenged is remembered, so `answer 2 …` needs no part named.
            try:
                node = generation.resolve_section_node(session, rev, section_title)
                _tctx.set_section(args.get("user_id"), node.text)
            except Exception:  # noqa: BLE001 - remembering is a convenience, never a failure
                pass
            return _t("challenge", args, section=section_title, report=report)
        finally:
            session.close()
            engine.dispose()

    try:
        return _sync()
    except Exception as e:
        from talkmaster.siyuan.generation import DraftRequiredError, SectionNotFoundError
        if isinstance(e, SectionNotFoundError):
            return f"🤔 {e}"
        if isinstance(e, DraftRequiredError):
            return f"✍️ {e}"
        logger.error(f"challenge_section failed: {e}")
        return _t("error", args)


# ── Stage 4: Evaluation ──────────────────────────────────────────────

def set_golden_thread(args: dict, **kwargs) -> str:
    thread = (args.get("thread") or "").strip()
    active_revision = args.get("active_revision")
    revision_name = args.get("revision_name")

    """Set the golden thread — the speaker's central message, in their words.

    The thread anchors every coaching stage (the challenge audits drift
    from it; the memory deck memorizes it). It must come from the SPEAKER
    — never propose one; ask them to state it.

    Args:
        thread: The speaker's central message (one sentence, their words).
        active_revision: Auto-injected from context.
        revision_name: Explicit override.
    """
    rev_name = _tctx.active_revision(args) or ""
    if not rev_name:
        return _t("no_active_revision", args)
    if not thread:
        return _t("thread_ask", args)

    def _sync():
        from talkmaster.database import Revision
        session, engine = _get_talkmaster_session()
        try:
            rev = session.query(Revision).filter_by(version_name=rev_name).first()
            if not rev:
                return _t("rev_not_found", args, name=rev_name)
            rev.golden_thread = thread
            session.commit()
            return _t("thread_done", args, name=rev_name, thread=thread)
        finally:
            session.close()
            engine.dispose()

    try:
        return _sync()
    except Exception as e:
        logger.error(f"set_golden_thread failed: {e}")
        return _t("error", args)


def evaluate_talk(args: dict, **kwargs) -> str:
    active_revision = args.get("active_revision")
    revision_name = args.get("revision_name")
    """Evaluate the SPEAKER'S OWN manuscript on the standard: the brochure's study points.

    Harvests the speaker's drafts from the section canvases and reads the seventeen study points a
    written draft can show, each with a quoted excerpt and the textbook sub-criteria it rests on.
    The scores are kept to choose what to work on; none is shown, because the book promises that
    no tool gives a talk a score. The reply says what is strong, what to improve and where to work.

    Args:
        active_revision: Auto-injected from context.
        revision_name: Explicit override (from AI/direct call).
    """
    rev_name = _tctx.active_revision(args) or ""
    if not rev_name:
        return _t("no_active_revision", args)
    def _sync():
        import json as _json

        from talkmaster import standard
        from talkmaster.database import Revision, WorkflowRun
        from talkmaster.siyuan import generation
        from talkmaster.workflows.graphs import evaluation_workflow

        session, engine = _get_talkmaster_session()
        try:
            rev = session.query(Revision).filter_by(version_name=rev_name).first()
            if not rev:
                return _t("rev_not_found", args, name=rev_name)

            manuscript, missing = generation.collect_speaker_manuscript(rev_name, session)
            if not manuscript:
                return _t("eval_no_drafts", args)

            state = {
                "manuscript_text": manuscript,
                "language": rev.language or "en",
                "db_session": session,
            }
            result = evaluation_workflow.invoke(state)
            evaluation = result.get("evaluation_result", {})

            # The run names the batch; the scores sit on the study points, each with its
            # excerpt and the sub-criteria it rests on (talkmaster.standard).
            run = WorkflowRun(
                revision_id=rev.id,
                workflow_name="self_assessment",
                status="completed",
                context_json=_json.dumps({
                    "ai_score": evaluation.get("overall_score"),
                    "standard": evaluation.get("standard"),
                    "version": evaluation.get("version"),
                }),
            )
            session.add(run)
            session.flush()
            standard.persist_scores(session, rev.id, evaluation, run_id=run.id)
            rev.rubric_version = evaluation.get("version") or rev.rubric_version
            session.commit()

            # No memory deck in SiYuan any more: the talk's deck is in Anki, one deck per outline,
            # woken when the talk was prepared (the book: one deck, not two).

            lines = [_t("eval_title", args, name=rev_name)]
            if missing:
                lines.append(_t("eval_missing", args, missing=", ".join(missing[:3])))
            for s in (evaluation.get("strengths") or [])[:3]:
                lines.append(f"\u2705 {s}")
            for imp in (evaluation.get("improvements") or [])[:3]:
                lines.append(f"\U0001f536 {imp}")
            focus = evaluation.get("focus") or [
                e["number"] for e in standard.lowest(standard.latest_scores(session, rev.id))
            ]
            if focus:
                lang = _lang_of(args)
                lines.append(_t("eval_focus", args, points="; ".join(standard.name(n, lang) for n in focus)))
            lines.append(_t("eval_next", args))
            return "\n".join(lines)
        finally:
            session.close()
            engine.dispose()

    try:
        return _sync()
    except Exception as e:
        logger.error(f"evaluate_talk failed: {e}")
        return _t("error", args)


def get_evaluation_scores(args: dict, **kwargs) -> str:
    active_revision = args.get("active_revision")
    revision_name = args.get("revision_name")

    """The latest evaluation's scores, by study point.

    Args:
        active_revision: Auto-injected from context.
        revision_name: Explicit override.

    Returns:
        One line per study point in the reader's language with the sub-criteria found weak,
        the overall, and the two points to work on next. An older score kept on a textbook
        point shows under the study point that absorbs it.
    """
    rev_name = _tctx.active_revision(args) or ""
    if not rev_name:
        return _t("no_active_revision", args)
    def _sync():
        from talkmaster import standard
        from talkmaster.database import Revision
        session, engine = _get_talkmaster_session()
        try:
            rev = session.query(Revision).filter_by(version_name=rev_name).first()
            if not rev:
                return _t("rev_not_found", args, name=rev_name)

            entries = standard.latest_scores(session, rev.id)
            if not entries:
                return _t("scores_none", args, name=rev_name)

            lang = _lang_of(args)
            lines = [_t("scores_title", args, name=rev_name)]
            # What to work on, in the words of the sub-criteria; the numbers stay in the store.
            for e in entries:
                weak = e["weak_names"] or e["legacy_names"]
                if weak and e["score"] < 4:
                    lines.append(_t("scores_point", args, unit=standard.unit_word(lang), n=e["number"],
                                    title=standard.title(e["number"], lang), weak=", ".join(weak)))
            lines.append(_t("scores_weak", args))
            low = standard.lowest(entries, 2)
            lines.append(_t("scores_focus", args,
                            points="; ".join(standard.name(e["number"], lang) for e in low)))
            return "\n".join(lines)
        finally:
            session.close()
            engine.dispose()

    try:
        return _sync()
    except Exception as e:
        logger.error(f"get_evaluation_scores failed: {e}")
        return _t("error", args)


# ── Stage 5: Rehearsal ───────────────────────────────────────────────

def rehearsal_cue(args: dict, **kwargs) -> str:
    active_revision = args.get("active_revision")
    revision_name = args.get("revision_name")

    """Generate AI delivery coaching cues for rehearsal of a talk revision.

    Args:
        active_revision: Auto-injected from context.
        revision_name: Explicit override.

    Returns:
        Personalized delivery cues: pacing, pauses, emphasis, eye contact.
    """
    rev_name = _tctx.active_revision(args) or ""
    if not rev_name:
        return _t("no_active_revision", args)
    def _sync():
        from talkmaster.database import Revision, RehearsalRecord
        from talkmaster.llm import completion
        import datetime

        session, engine = _get_talkmaster_session()
        try:
            # ── Stage gate: evaluation must have been done ────────────────
            gate = _gate_evaluation_done(session, rev_name)
            if gate:
                return gate

            rev = session.query(Revision).filter_by(version_name=rev_name).first()
            if not rev:
                return _t("rev_not_found", args, name=rev_name)

            # Real rehearsals only: voice notes and timed runs. The cue rows of old never counted.
            rehearsal_count = (
                session.query(RehearsalRecord)
                .filter_by(revision_id=rev.id)
                .filter(RehearsalRecord.section_title != CUE_RECORD_TITLE)
                .count()
            )
            # The cues are about this talk: the speaker's one line and his own drafts, nothing else.
            try:
                from talkmaster.siyuan import generation
                drafts, _missing = generation.collect_speaker_manuscript(rev_name, session)
            except Exception as e:  # the notebook may be unreachable; the thread still gives cues something to hold
                logger.warning(f"rehearsal_cue: drafts unavailable ({e})")
                drafts = ""
            thread = (rev.golden_thread or "").strip() or "(not set yet)"
            # The standard for delivery: the brochure's study points of delivery, with the brochure's
            # own leads in the speaker's language (talkmaster.standard).
            from talkmaster import standard
            points = standard.leads_text(rev.language, [p.number for p in standard.delivery_side()])
            prompt = (
                f"You are a public speaking coach in a congregation. The speaker is preparing rehearsal "
                f"#{rehearsal_count + 1} of the talk revision '{rev_name}'. "
                f"Respond in {standard.language_name(rev.language)}.\n\n"
                f"The speaker's one line, the central message in his own words: {thread}\n\n"
                f"The speaker's own draft, section by section:\n{drafts[:6000] or '(no draft yet)'}\n\n"
                f"The standard for delivery is the teaching brochure's study points below, with the brochure's "
                f"own leads:\n{points}\n\n"
                f"Give 5 short, actionable delivery cues. Each names the study point it serves and is tied to a "
                f"sentence of THIS draft (quote two or three of its words): where to pause, which word to lean on, "
                f"where to slow down, where the one line should be heard again, how the last sentence should land. "
                f"Be specific, warm, and concise. Each cue at most 2 sentences. Never rewrite the draft."
            )
            cues = completion(prompt=prompt)
            # No record: cues are advice, not a rehearsal. Only a voice note or a timed run counts.
            return _t("rehearsal_title", args, n=rehearsal_count + 1, name=rev_name, cues=cues)
        finally:
            session.close()
            engine.dispose()

    try:
        return _sync()
    except Exception as e:
        logger.error(f"rehearsal_cue failed: {e}")
        return _t("error", args)


# ── Stage 6: Export ──────────────────────────────────────────────────

def export_talk_summary(args: dict, **kwargs) -> str:
    active_revision = args.get("active_revision")
    revision_name = args.get("revision_name")

    """Assemble and export the final talk manuscript summary.

    Args:
        active_revision: Auto-injected from context.
        revision_name: Explicit override.

    Returns:
        A condensed version of the full manuscript for review.
    """
    rev_name = _tctx.active_revision(args) or ""
    if not rev_name:
        return _t("no_active_revision", args)
    def _sync():
        from talkmaster.siyuan import generation
        session, engine = _get_talkmaster_session()
        try:
            # ── Stage gate: must have rehearsed at least once ─────────────
            gate = _gate_rehearsal_done(session, rev_name)
            if gate:
                return gate

            result = generation.assemble_manuscript(
                version_name=rev_name,
                db=session,
                source="speaker",     # the export is the speaker's own manuscript, never the model's
            )
            if result:
                siyuan_url = _siyuan_doc_url(result)
                return _t("export_ok", args, name=rev_name, url=siyuan_url)
            return _t("export_failed", args, name=rev_name)
        finally:
            session.close()
            engine.dispose()

    try:
        return _sync()
    except Exception as e:
        logger.error(f"export_talk_summary failed: {e}")
        return _t("error", args)


# ── Cost Reporting ───────────────────────────────────────────────────

def cost_report(args: dict, **kwargs) -> str:
    """Show LLM token usage and estimated cost for the current talkmaster session.

    Returns:
        Token counts and estimated USD cost for this preparation session.
    """
    def _sync():
        from talkmaster.llm import get_session_usage
        usage = get_session_usage()
        return _t("cost", args, prompt=usage.prompt_tokens, completion=usage.completion_tokens,
                  total=usage.total_tokens, usd=usage.estimated_cost_usd)

    try:
        return _sync()
    except Exception as e:
        logger.error(f"cost_report failed: {e}")
        return _t("error", args)


# ── JWLinker Integration ─────────────────────────────────────────────

def _get_jwlinker_cards(pub_code: str, topic_name: Optional[str] = None,
                        language: str = "Haitian", locale: str = "CR"):
    """Fetch parsed cards from jwlinker DB for a given publication.

    Returns a list of AnkiCard objects. Reuses jwlinker's existing
    get_cards_for_generate() pipeline with a synthetic args namespace.
    """
    from types import SimpleNamespace
    from jwlinker.commands.db import get_cards_for_generate

    args = SimpleNamespace(
        pub=pub_code,
        lang_id=None,
        language=language,
        locale=locale,
        format=None,
        category=None,
        topic=topic_name,
        verbose=False,
        stories_as_cards=False,
    )
    return get_cards_for_generate(args)


# The talk's deck in Anki. The study decks live in the box's Anki collection (jwlinker builds them
# and syncs them as a device); a talk's own cards stay suspended until the talk is prepared. The
# gateway never writes the collection: it asks jwlinker's client tool, in the background, to
# switch one talk's cards on (`jwlinker anki activate --talk N --lang L`), and says so plainly
# when that tool or its credentials are not on the box. A talk whose outline is older than its
# twin in another language says so in its report ("outdated", "twin_langs"): the reply that
# started the wake says it when the report comes in time, else the run tells the owner itself.
#
# The same tool answers by tag. A focus brings its study points' cards forward
# (`activate --tag jwl::th::pNN --lang L --front`: the brochure's, the textbook studies' and the
# fresh cases', which all carry the point's tag), and the deck_wake job wakes the textbook and the
# cases once the brochure's index is learned (`status --tag jwl::th --kind th_number`, then
# `activate --tag`). The client's tag search takes one tag (letters, digits and . : _ - only), so
# the language cannot ride inside it: it goes as `--lang`, which the client adds to the query
# (tag:jwl::lang::L), and a report whose query lacks it is logged.

ANKI_CREDENTIALS_DEFAULT = "/etc/jwlinker/anki-client.env"
_ANKI_LANGS = {"ht": "ht", "hat": "ht", "cr": "ht", "en": "en", "eng": "en", "fr": "fr", "fra": "fr", "es": "es", "spa": "es",
               # the publications' own language numbers, and the names people write
               "51": "ht", "0": "en", "3": "fr", "1": "es",
               "kreyol": "ht", "kreyòl": "ht", "creole": "ht", "haitian": "ht", "english": "en",
               "french": "fr", "francais": "fr", "français": "fr", "spanish": "es", "espanol": "es", "español": "es"}
# The fresh cases exist in English only (jwlinker's res/th_cases.json).
ANKI_CASES_LANG = "en"
# One wake at a time: the client tool holds a lock it does not wait for, so a second run started
# while the first still syncs would be refused and lost.
_ANKI_LOCK = threading.Lock()
# The name of every thread that runs the client tool (tests and jobs wait for them by it).
ANKI_THREAD = "anki-activate"


def _jwlinker_bin() -> Optional[str]:
    """The jwlinker command: JWLINKER_BIN, else the one on PATH, else the one beside this Python."""
    import shutil
    import sys

    explicit = (os.getenv("JWLINKER_BIN") or "").strip()
    if explicit:
        return explicit if os.access(explicit, os.X_OK) else None
    found = shutil.which("jwlinker")
    if found:
        return found
    beside = os.path.join(os.path.dirname(sys.executable), "jwlinker")
    return beside if os.access(beside, os.X_OK) else None


def _anki_credentials_ok() -> bool:
    """Readable here, and closed to others: the client tool refuses a credentials file that other
    accounts can read or write, so such a file counts as missing before anything starts."""
    import stat

    path = os.getenv("ANKI_CREDENTIALS_FILE") or ANKI_CREDENTIALS_DEFAULT
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return False
    if mode & (stat.S_IROTH | stat.S_IWOTH):
        logger.warning(f"anki activate: {path} is readable or writable by others; the client refuses it (chmod 600)")
        return False
    return os.access(path, os.R_OK)


def _anki_report(stdout: str) -> str:
    """The client's report in one line: its counts, warnings and errors (it prints indented JSON)."""
    text = (stdout or "").strip()
    try:
        report = json.loads(text)
    except ValueError:
        return text.splitlines()[-1][:300] if text else ""
    if not isinstance(report, dict):
        return text[:300]
    parts = [f"{k}={v}" for k, v in report.items() if isinstance(v, int) and not isinstance(v, bool) and v]
    for key in ("errors", "warnings"):
        if report.get(key):
            parts.append(f"{key}: " + "; ".join(str(x) for x in report[key])[:300])
    return ", ".join(parts)[:500]


def _report_dict(stdout: str) -> dict:
    """The client's JSON report as a dict ({} when it printed none)."""
    try:
        report = json.loads((stdout or "").strip())
    except ValueError:
        return {}
    return report if isinstance(report, dict) else {}


def _anki_run(argv: list[str]) -> Optional[dict]:
    """Run the client tool and log its report; never raises (it runs off the request, or in a job).
    Returns the client's report (its JSON, with the exit status under "exit_code"), or None when
    the tool could not be started."""
    import subprocess

    with _ANKI_LOCK:
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"anki {' '.join(argv[2:3])} could not run: {e}")
            return None
    report = _anki_report(proc.stdout)
    if proc.returncode == 0:
        logger.info(f"anki {' '.join(argv[2:])}: {report}")
    else:
        logger.warning(f"anki {' '.join(argv[2:])} exited {proc.returncode}: {report} {(proc.stderr or '').strip()[-300:]}")
    return {**_report_dict(proc.stdout), "exit_code": proc.returncode}


def deck_tool_ready() -> bool:
    """Whether a talk's deck can be switched on or put to rest from here."""
    return bool(_jwlinker_bin()) and _anki_credentials_ok()


def anki_lang(language, what: str = "deck") -> str:
    """The deck language (ht, en, fr, es) of a language as the gateway meets it: a code, a
    publication's language number or a name. An unknown one is Kreyòl, and the log says so."""
    raw = str(language or "ht").strip().lower()
    lang = _ANKI_LANGS.get(raw)
    if lang is None:
        logger.warning(f"anki {what}: language {language!r} is not known; the Kreyòl deck is used")
        return "ht"
    return lang


def _deck_tool(what: str) -> Optional[str]:
    """The jwlinker command when it and its credentials are here; else None, said in the log."""
    binary = _jwlinker_bin()
    if binary and _anki_credentials_ok():
        return binary
    logger.warning(f"anki {what}: "
                   + ("the jwlinker command is missing" if not binary else "the Anki client credentials are missing"))
    return None


def _reply_wait() -> float:
    """How long a reply may wait for the client's report: RiveBot gives a tool ten seconds."""
    try:
        return max(0.0, float(os.getenv("ANKI_REPLY_WAIT_S", "6")))
    except ValueError:
        return 6.0


class _TalkWake:
    """One talk's wake, run in the background, and who says what its report found: the reply that
    waits for it when the report comes in time, else the run itself, to the owner."""

    def __init__(self, talk: str, lang: str, argv: list[str]):
        self.talk, self.lang, self.argv = talk, lang, argv
        self.report: Optional[dict] = None
        self.done = threading.Event()      # the client has answered
        self.settled = threading.Event()   # a reply took the news, or stopped waiting for it
        self.told = False


# The latest wake of each (talk, language), for the reply that started it to read its report.
_WAKES: dict = {}
_WAKES_LOCK = threading.Lock()


def _outdated(report) -> bool:
    return isinstance(report, dict) and report.get("outdated") is True


def outdated_line(talk, lang: str, report: dict, args: Optional[dict]) -> str:
    """The plain line for a talk whose outline is out of date: older than its twin in another
    language (the source language first, English: the outlines are revised there), whose deck is
    in Anki too; or, with no twin, one whose parts do not add up to its length."""
    from app.graph.tools.talkprep_text import deck_language

    twins = []
    for raw in report.get("twin_langs") or []:
        code = _ANKI_LANGS.get(str(raw).strip().lower(), str(raw).strip().lower())
        if code and code != lang and code not in twins:
            twins.append(code)
    twins.sort(key=lambda code: code != "en")
    if twins:
        return _t("deck_outdated", args, talk=talk, lang=deck_language(lang, args),
                  twin=deck_language(twins[0], args))
    return _t("deck_outdated_alone", args, talk=talk, lang=deck_language(lang, args))


def _tell_owner_outdated(wake: _TalkWake) -> None:
    """No reply took the news in time (or none waited: a preparation from the nightly sync): the
    owner is told, in his own language, through notify_admin."""
    try:
        from app.graph.tools.email import notify_admin

        line = outdated_line(wake.talk, wake.lang, wake.report or {}, None)
        if not notify_admin(_t("deck_outdated_subject", None, talk=wake.talk), line):
            logger.warning(f"anki activate: talk {wake.talk} ({wake.lang}) is outdated; the owner could not be told")
    except Exception as e:  # noqa: BLE001 - a background run never raises
        logger.warning(f"anki activate: telling the owner that talk {wake.talk} is outdated failed: {e}")


def _run_talk_wake(wake: _TalkWake) -> None:
    report = _anki_run(wake.argv)
    with _WAKES_LOCK:
        wake.report = report
    wake.done.set()
    if not _outdated(report):
        return
    wake.settled.wait(_reply_wait())   # a reply that waits for this run says it
    with _WAKES_LOCK:
        if wake.told:
            return
        wake.told = True
    _tell_owner_outdated(wake)


def talk_deck_outdated_line(number, language, args: Optional[dict], started: float) -> Optional[str]:
    """The reply's line when the wake started for this talk reports, within the reply's wait
    (counted from `started`, a time.monotonic()), that the talk's outline is out of date; the news
    is then this reply's to give and nobody else gives it. None when the outline is current, when
    no wake was started, or when the report comes too late: the run then tells the owner itself."""
    import time

    try:
        key = (str(int(str(number))), _ANKI_LANGS.get(str(language or "ht").strip().lower(), "ht"))
    except ValueError:
        return None
    with _WAKES_LOCK:
        wake = _WAKES.get(key)
    if wake is None:
        return None
    if not wake.done.wait(max(0.0, started + _reply_wait() - time.monotonic())):
        wake.settled.set()
        return None
    with _WAKES_LOCK:
        if wake.told or not _outdated(wake.report):
            return None
        wake.told = True
    wake.settled.set()
    return outdated_line(wake.talk, wake.lang, wake.report, args)


def _talk_deck_command(verb: str, number, language: Optional[str]) -> str:
    """Run `jwlinker anki <verb> --talk N --lang L` in the background (activate: the talk's cards on,
    and its own deck at the top of Anki; rest: that deck gone, the cards asleep again). Returns
    'started', or 'missing' when the command or its credentials are not on the box."""
    lang = anki_lang(language, f"{verb} for talk {number}")
    binary = _deck_tool(f"{verb} for talk {number}")
    if not binary:
        return "missing"
    talk = str(int(str(number)))
    argv = [binary, "anki", verb, "--talk", talk, "--lang", lang]
    if verb == "activate":
        wake = _TalkWake(talk, lang, argv)
        with _WAKES_LOCK:
            _WAKES[(talk, lang)] = wake
        threading.Thread(target=_run_talk_wake, args=(wake,), name=ANKI_THREAD, daemon=True).start()
    else:
        threading.Thread(target=_anki_run, args=(argv,), name=ANKI_THREAD, daemon=True).start()
    return "started"


def activate_talk_deck(number, language: Optional[str]) -> str:
    """Switch one talk's cards on in Anki, with its own deck at the top of the list."""
    return _talk_deck_command("activate", number, language)


def rest_talk_deck(number, language: Optional[str]) -> str:
    """After the talk: its own deck goes, its cards go back to sleep (the book: let the deck rest)."""
    return _talk_deck_command("rest", number, language)


def _tag_argv(binary: str, verb: str, tag: str, lang: str, *flags: str) -> list[str]:
    return [binary, "anki", verb, "--tag", tag, "--lang", lang, *flags]


def _check_scope(argv: list[str], report) -> None:
    """A tag run is limited to one language by `--lang`; a client that did not apply it shows so in
    its query (the report's "query"), and the log says so."""
    if not isinstance(report, dict) or "--lang" not in argv or not report.get("query"):
        return
    lang = argv[argv.index("--lang") + 1]
    if f"jwl::lang::{lang}" not in str(report["query"]):
        logger.warning(f"anki {' '.join(argv[2:])}: the client's query {report['query']!r} is not limited to {lang}")


def run_tag_command(verb: str, tag: str, language, *flags: str) -> Optional[dict]:
    """`jwlinker anki <verb> --tag TAG --lang L [flags]` now, in this thread (a job's question or
    wake), one run at a time like every other; the client's report, or None when the tool or its
    credentials are missing or it could not be started."""
    lang = anki_lang(language, f"{verb} {tag}")
    binary = _deck_tool(f"{verb} {tag}")
    if not binary:
        return None
    argv = _tag_argv(binary, verb, tag, lang, *flags)
    report = _anki_run(argv)
    _check_scope(argv, report)
    return report


def point_tag(point) -> Optional[str]:
    """The tag of a brochure study point (jwl::th::p08) for a focus point ('8', or '8.45' for one
    of its textbook sub-criteria); its textbook studies and its fresh cases carry it too."""
    try:
        n = int(str(point).strip().split(".")[0])
    except ValueError:
        return None
    return f"jwl::th::p{n:02d}" if 1 <= n <= 20 else None


def _run_in_order(runs: list[list[str]]) -> None:
    for argv in runs:
        _check_scope(argv, _anki_run(argv))


def bring_points_forward(points, language) -> str:
    """A focus is set: each point's cards first in Anki, in the background
    (`activate --tag jwl::th::pNN --lang L --front`): the brochure's and the textbook studies' in
    the speaker's language, and the fresh cases, which exist in English (for a speaker in another
    language, the English run of a point takes the English notes under its tag: today the cases
    alone, the English brochure and textbook not being in the collection). Each run puts its new
    cards at the very front of the new cards, so the runs go in reverse, in one thread: the first
    point's cards in his language lead, then its cases, then the second point's. Returns 'started',
    'missing' (the tool or its credentials are not here) or 'none' (no point to bring)."""
    tags = [tag for tag in (point_tag(p) for p in points or []) if tag]
    if not tags:
        return "none"
    lang = anki_lang(language, "focus")
    binary = _deck_tool("focus " + " ".join(tags))
    if not binary:
        return "missing"
    runs = []
    for tag in reversed(tags):
        if lang != ANKI_CASES_LANG:
            runs.append(_tag_argv(binary, "activate", tag, ANKI_CASES_LANG, "--front"))
        runs.append(_tag_argv(binary, "activate", tag, lang, "--front"))
    threading.Thread(target=_run_in_order, args=(runs,), name=ANKI_THREAD, daemon=True).start()
    return "started"


def wait_for_deck_runs(timeout: float = 900.0) -> None:
    """A job's process ends when its main returns, and systemd then stops what it started: a job
    that may have started a wake (a preparation's hook) lets the runs finish first."""
    import time

    end = time.monotonic() + timeout
    for th in threading.enumerate():
        if th.name == ANKI_THREAD and th is not threading.current_thread():
            th.join(max(0.0, end - time.monotonic()))


def _s34_number(talk) -> Optional[str]:
    """The S-34 number of a talk imported from the public talk outlines, else None. Only those
    have a deck: a talk's row id, or the leading number of another publication's outline, would
    switch on the cards of whichever S-34 talk carries that number."""
    if talk is None:
        return None
    number = _jw_number(getattr(talk, "name", "") or "")
    if not number:
        return None
    source = getattr(talk, "source_file", None) or ""
    if not source and getattr(talk, "outline_json", None):
        try:
            source = (json.loads(talk.outline_json).get("talk_metadata") or {}).get("source_file") or ""
        except (ValueError, AttributeError):
            source = ""
    return str(int(number)) if str(source).strip().lower().startswith("jwlinker:s34/") else None


def _deck_on_revision(revision) -> None:
    """talkmaster.hooks: a preparation was created, whichever path made it: its talk's deck on
    (an S-34 talk only)."""
    if revision is None or revision.talk is None:
        return
    number = _s34_number(revision.talk)
    if number is None:
        logger.info(f"anki activate: talk id {revision.talk.id} is not an S-34 outline; no deck")
        return
    activate_talk_deck(number, revision.language)


def register_revision_hooks() -> None:
    """Once at startup (the gateway, the nightly sync): idempotent."""
    try:
        from talkmaster import hooks
    except ImportError:   # a box without the talk-prep engine
        return
    hooks.register(_deck_on_revision)


def _current_talk_and_language(args: dict):
    """(whether a talk is chosen, its S-34 number or None, language) of the talk this person
    prepares; (False, None, None) when none is."""
    from talkmaster.database import Revision, Talk

    talk_id = _tctx.active_talk_id(args)
    if not talk_id:
        return False, None, None
    session, engine = _get_talkmaster_session()
    try:
        talk = session.get(Talk, int(talk_id))
        if talk is None:
            return False, None, None
        lang = None
        name = _tctx.active_revision(args)
        if name:
            rev = session.query(Revision).filter_by(version_name=name).first()
            if rev is not None and rev.talk_id == talk.id:
                lang = rev.language
        if not lang:
            from talkmaster.outline_parser import parse_talk_outline_from_string

            model = parse_talk_outline_from_string(talk.outline_json) if talk.outline_json else None
            lang = model.talk_metadata.language if model else None
        return True, _s34_number(talk), (lang or "ht")
    finally:
        session.close()
        engine.dispose()


def generate_anki_deck(args: dict, **kwargs) -> str:
    """Switch the current talk's cards on in Anki ('kat anki', the Study row): the talk being
    prepared, or the talk number given. The decks are in the box's Anki already; nothing is
    downloaded.

    Args:
        pub_code: A talk number, or a publication code (the other publications' decks are in
            Anki already, nothing to do).
        topic_name: Unused; kept for the callers that still send it.
    """
    import time

    started = time.monotonic()
    pub = str(args.get("pub_code") or "").strip()
    try:
        if pub and not pub.isdigit() and pub.lower() != "s34":
            return _t("deck_in_anki", args, what=_pub_name(pub, args))
        chosen, number, lang = _current_talk_and_language(args)
        if pub.isdigit():
            asked = str(int(pub))
            if number != asked:
                # not the talk he prepares: the language he reads in (none given: Kreyòl)
                lang = args.get("lang")
            number = asked
        elif not chosen:
            return _t("deck_which_talk", args)
        elif not number:
            return _t("deck_not_s34", args)
        if activate_talk_deck(number, lang) != "started":
            return _t("deck_no_tool", args)
        reply = _t("deck_activating", args, talk=number)
        outdated = talk_deck_outdated_line(number, lang, args, started)
        return f"{reply}\n\n{outdated}" if outdated else reply
    except Exception as e:
        logger.error(f"generate_anki_deck failed: {e}")
        return _t("error", args)


def push_to_siyuan(args: dict, **kwargs) -> str:
    pub_code = args.get("pub_code")
    topic_name = args.get("topic_name")

    """Push JW publication content to SiYuan as a structured document tree.

    Creates a two-level tree (sections → lessons) with scripture links and
    spaced-repetition flashcards. Requires SIYUAN_NOTEBOOK_ID env var.

    Args:
        pub_code: Publication code (e.g., 's34', 'lmd', 'scl').
        topic_name: Optional topic name filter (partial match OK).

    Returns:
        SiYuan root document ID, or an error message.
    """
    def _sync():
        import re
        from jwlinker.exporters.siyuan import SiYuanExporter

        notebook_id = os.getenv("SIYUAN_NOTEBOOK_ID")
        if not notebook_id:
            return _t("siyuan_not_configured", args)

        cards = _get_jwlinker_cards(pub_code, topic_name)
        if not cards:
            return _t("deck_none", args, what=_pub_name(pub_code, args) + (f" · {topic_name}" if topic_name else ""))
        # Format pub code for display (s34 → S-34)
        m = re.match(r'^([a-zA-Z]+)(\d+)$', pub_code)
        display_code = f"{m.group(1).upper()}-{m.group(2)}" if m else pub_code.upper()
        root_name = f"{display_code}_CR"

        exporter = SiYuanExporter(
            notebook_id=notebook_id,
            root_name=root_name,
            language="Haitian",
            locale="CR",
        )
        exporter.add_cards(cards)
        root_id = exporter.export(replace=False)

        siyuan_url = _siyuan_doc_url(root_id)
        return _t("siyuan_ok", args, n=len(cards), url=siyuan_url)

    try:
        return _sync()
    except Exception as e:
        logger.error(f"push_to_siyuan failed: {e}")
        return _t("error", args)


# ── Stage 5b: Voice-note rehearsal analysis ──────────────────────────

def _audio_lines(args, m, label, *, rev=None, target_min=0, timing_score=None) -> list[str]:
    """The measure, said: the time against the target when there is one (over or under, never a
    score), the pauses, and the two questions the book asks after a full run."""
    elapsed = int(m.duration)
    mins, secs = divmod(elapsed, 60)
    lines = [_t("audio_title", args, label=label)]
    if timing_score is not None and target_min:
        off = elapsed - int(target_min) * 60
        diff = (_t("timing_on", args) if abs(off) < 5 else
                _t("timing_over", args, n=off) if off > 0 else _t("timing_under", args, n=-off))
        lines.append(_t("audio_timing", args, m=mins, s=secs, target=target_min, diff=diff))
    else:
        lines.append(_t("audio_free", args, m=mins, s=secs))
    lines.append(_t("audio_pauses", args, n=m.pauses, longest=m.longest_pause))
    if m.pauses == 0 and m.duration > 60:
        lines.append(_t("audio_no_pauses", args))
    elif m.longest_pause > 6:
        lines.append(_t("audio_long_gap", args, gap=m.longest_pause))
    if m.speech_ratio > 0.97 and m.duration > 60:
        lines.append(_t("audio_continuous", args))
    if rev is not None:
        # The book's two questions after a full run, answered yes or no: nothing is scored.
        lines.append(_t("audio_rate", args))
    else:
        lines.append(_t("audio_footer", args))
    return lines


_PART_ORDINAL = _re.compile(r"(?:(?:pati|partie|part|seksyon|section)\s*)?0*(\d+)\.?", _re.IGNORECASE)


def _is_decode_error(e: BaseException) -> bool:
    """Whether e is the store's 'this file does not decode' (False with an engine that has none)."""
    try:
        from talkmaster.recordings.ff import DecodeError
    except ImportError:
        return False
    return isinstance(e, DecodeError)


def _section_seq(talk_model, section_title: str):
    """The outline section a typed part names: its number ('2', 'pati 2', 'part 2'), else a
    fragment of its title; None for the whole talk or nothing that matches."""
    try:
        from talkmaster.recordings.words import part_number
    except ImportError:   # an engine without the recordings: the same ordinal, read here
        def part_number(text):
            m = _PART_ORDINAL.fullmatch((text or "").strip())
            return int(m.group(1)) if m else None

    if not section_title or talk_model is None:
        return None
    n = part_number(section_title)
    if n is not None and any(s.sequence == n for s in talk_model.outline):
        return n
    hit = next((s for s in talk_model.outline if section_title.lower() in s.title.lower()), None)
    return hit.sequence if hit else None


def _rehearse_into_store(args, urn: str, path, ctype: str, media_url: str, section_title: str,
                         revision_name: str) -> str:
    """The operator's voice note (courier's own copy, `path`): kept in the recordings (the
    original, byte for byte), filed as a take of the part, measured by the store's own method; its
    rehearsal row is the take's."""
    from app.graph.tools import audio_measure, recordings
    from talkmaster.database import RehearsalRecord, Revision
    from talkmaster.outline_parser import parse_talk_outline_from_string
    from talkmaster.recordings import measure, slots, store
    from talkmaster.recordings.slots import Slot, SlotError

    owner = recordings._owner(urn)
    session, engine = _get_talkmaster_session()
    try:
        rev = session.query(Revision).filter_by(version_name=revision_name).first() if revision_name else None
        if revision_name and rev is None:
            return _t("rev_not_found", args, name=revision_name)
        rec = store.ingest(session, owner, path, content_type=ctype, source="whatsapp", source_ref=media_url)
        talk_model = parse_talk_outline_from_string(rev.talk.outline_json) if rev is not None and rev.talk else None
        if rev is not None:
            number, lang = talk_handle(rev.talk), rev.language
            seq = _section_seq(talk_model, section_title)
            slot = Slot.talk(number, seq, language=lang) if seq else Slot.talk(number, language=lang, target="whole")
            try:
                link = slots.place(session, owner, rec, slot, attributed_by="manual")
            except SlotError:
                link = slots.attribute(session, owner, rec)
        else:
            link = slots.attribute(session, owner, rec)
        found = measure.latest(session, rec)
        if found is None:
            row = measure.measure_recording(session, rec)
            result = json.loads(row.result_json)
            if result.get("status") == measure.UNDECODABLE:
                return _t("audio_undecodable", args)
            if result.get("status") != measure.OK:
                return _t("error", args)
            found = result
        m = audio_measure.Measure(**measure.legacy(found))
        session.refresh(link)
        reh = session.get(RehearsalRecord, link.rehearsal_id) if link.rehearsal_id else None
        label = (link.part_title if link.target == "part" else None) or _t("whole_talk", args)
        target_min = round(reh.target_duration_seconds / 60) if reh is not None and reh.target_duration_seconds else 0
        lines = [_t("rec_saved", args, slot=recordings.describe(link, args), n=link.take_no)]
        lines += _audio_lines(args, m, label, rev=rev, target_min=target_min,
                              timing_score=reh.timing_score if reh is not None else None)
        return "\n".join(lines)
    finally:
        session.close()
        engine.dispose()


def rehearse_audio(args: dict, **kwargs) -> str:
    media_url = (args.get("media_url") or "").strip()
    section_title = (args.get("section_title") or "").strip()

    """Measure a WhatsApp voice-note rehearsal: duration, pauses, speech ratio.

    The falsifiable half of rehearsal, with no model turn and no transcript. The operator's
    recording is kept in the recordings store (the original untouched), filed as a take of the
    part (by its number or a word of its title; the whole talk otherwise) and measured by the
    store's method; the take keeps the rehearsal row the cadence and the export gate read. It is
    kept only when it is courier's own copy in the recordings' workspace, as at the door (the
    identity is the request's, never the arguments'). A voice note of anyone else, or a file from
    anywhere else, is only measured: it never enters the operator's store.

    Args:
        media_url: URL of the voice note (from the [Attachment: audio/...] line).
        section_title: Which section was rehearsed (optional; whole talk if omitted).
        active_revision: Auto-injected from context.
    """
    import mimetypes

    from app.graph.tools import audio_measure, recordings

    revision_name = _tctx.active_revision(args) or ""
    if not media_url:
        return _t("audio_ask", args)
    urn = recordings._caller(args, kwargs)
    if recordings.is_operator(urn) and recordings.store_available():
        ctype = mimetypes.guess_type(media_url.split("?", 1)[0])[0] or "application/octet-stream"
        try:
            path = recordings.courier_path(f"{ctype}:{media_url}")
            if path is not None:
                return _rehearse_into_store(args, urn, path, ctype, media_url, section_title, revision_name)
        except Exception as e:
            if _is_decode_error(e):
                return _t("audio_undecodable", args)
            logger.error(f"rehearse_audio (store) failed: {e}")
            return _t("error", args)

    def _sync():
        session = engine = rev = None
        target_min, target_label = 0, (section_title or _t("whole_talk", args))
        if revision_name:
            from talkmaster.database import RehearsalRecord, Revision
            from talkmaster.outline_parser import parse_talk_outline_from_string
            session, engine = _get_talkmaster_session()
        try:
            if session is not None:
                rev = session.query(Revision).filter_by(version_name=revision_name).first()
                if not rev:
                    return _t("rev_not_found", args, name=revision_name)
                talk_model = parse_talk_outline_from_string(rev.talk.outline_json)
                target_label = _t("whole_talk", args)
                if talk_model:
                    seq = _section_seq(talk_model, section_title)
                    sec = next((s for s in talk_model.outline if s.sequence == seq), None) if seq else None
                    if sec:
                        target_min, target_label = sec.duration_minutes, sec.title
                    if not target_min:
                        target_min = sum(s.duration_minutes for s in talk_model.outline)

            path = audio_measure.download(media_url)
            try:
                m = audio_measure.measure(path)
            finally:
                os.unlink(path)

            timing_score = None
            if rev is not None and target_min:
                target_s = target_min * 60
                diff_pct = abs(int(m.duration) - target_s) / target_s * 100
                timing_score = (10 if diff_pct <= 5 else 8 if diff_pct <= 10
                                else 6 if diff_pct <= 20 else 4 if diff_pct <= 30 else 2)
                session.add(RehearsalRecord(
                    revision_id=rev.id,
                    section_title=target_label,
                    kind="voice",
                    target_duration_seconds=target_s,
                    actual_duration_seconds=int(m.duration),
                    timing_score=timing_score,
                    notes=(f"voice note: {m.pauses} pause(s) ≥0.6s, "
                           f"{m.silence_total:.0f}s silence, longest {m.longest_pause:.1f}s, "
                           f"speech ratio {m.speech_ratio:.0%}"),
                ))
                session.commit()
            return "\n".join(_audio_lines(args, m, target_label, rev=rev, target_min=target_min,
                                           timing_score=timing_score))
        finally:
            if session is not None:
                session.close()
                engine.dispose()

    try:
        return _sync()
    except Exception as e:
        if _is_decode_error(e):
            return _t("audio_undecodable", args)
        logger.error(f"rehearse_audio failed: {e}")
        return _t("error", args)
