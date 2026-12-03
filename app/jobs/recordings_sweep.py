"""🎙️ Recordings sweep — the operator's recordings that never reached the door. Every 10 min.

A voice note normally reaches the store through the directory line's webhook (or a TalkPrep list's
attachment branch). Some never do: a wait in another flow swallows it, an open ticket keeps the
catch-all from running, a webhook fails, the gateway restarts mid-turn. RapidPro has them all the
same, so this job reads temba's message table (SELECT only) for the operator's inbound messages
in the directory's workspace that carry sound or video, newer than its watermark and older than
a short grace period (RECORDINGS_SWEEP_GRACE_MINUTES, 2: the door's webhook may still be on its
way), and keeps the
ones the store does not hold yet (by WhatsApp id, then by their bytes) in the inbox, waiting for
"which part?". One short line tells him, on the recordings line. Then the measures still pending
(a restart can cut a background measure short) are made.

Idempotent: a message already kept is skipped without opening its file; the watermark is moved
only past what was handled. Quiet when there is nothing to do; a problem is logged and the next
run tries again.

Run: /opt/iiab/ai-gateway/.venv/bin/python -m app.jobs.recordings_sweep
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone

from loguru import logger

BATCH = 200          # messages read per run
MEASURE_BATCH = 20   # pending measures made per run (each a few seconds)


def _org() -> int:
    raw = os.getenv("RECORDINGS_SWEEP_ORG", "3").strip()
    return int(raw) if raw.isdigit() else 3


def _grace() -> timedelta:
    """How old a message must be before the sweep reads it: the door's webhook runs a moment
    after courier saves the message (longer when mailroom is behind), and a note the webhook is
    about to file must not be taken for a lost one. A younger message is read on the next run."""
    try:
        return timedelta(minutes=max(0.0, float(os.getenv("RECORDINGS_SWEEP_GRACE_MINUTES", "2"))))
    except ValueError:
        return timedelta(minutes=2)


def _lookback() -> timedelta:
    """Where a first run starts, with no watermark yet."""
    try:
        return timedelta(hours=float(os.getenv("RECORDINGS_SWEEP_LOOKBACK_HOURS", "48")))
    except ValueError:
        return timedelta(hours=48)


def _operator_paths() -> list[str]:
    """The operator's WhatsApp numbers as temba writes a URN's path (digits, no '+')."""
    out = []
    for entry in (x.strip() for x in os.getenv("ADMIN_PHONE", "").split(",")):
        if entry and "@" not in entry:
            digits = re.sub(r"\D", "", entry)
            if digits:
                out.append(digits)
    return out


def _db_uri() -> str:
    return os.getenv("POSTGRES_URI", "").replace("+asyncpg", "").replace("+psycopg", "")


SQL = (
    "select m.id, m.uuid::text, m.external_identifier, m.attachments, coalesce(m.text, ''), m.created_on "
    "from msgs_msg m join contacts_contacturn u on u.id = m.contact_urn_id "
    "where m.org_id = %s and m.direction = 'I' and cardinality(m.attachments) > 0 "
    "and u.scheme = 'whatsapp' and u.path = any(%s) and m.created_on >= %s and m.created_on < %s "
    "order by m.created_on, m.id limit %s"
)


def fetch_messages(org: int, paths: list[str], since: datetime, limit: int = BATCH, *,
                   until: datetime | None = None) -> list[dict]:
    """The operator's inbound messages with attachments from `since` up to `until` (excluded;
    now when not given), SELECT only, in a read-only session. Raises when the database cannot be
    read."""
    until = until or datetime.now(timezone.utc)
    import psycopg

    uri = _db_uri()
    if not uri.startswith("postgresql"):
        raise RuntimeError("no PostgreSQL URI configured")
    with psycopg.connect(uri, connect_timeout=5) as conn:
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute(SQL, (org, paths, since, until, limit))
            rows = cur.fetchall()
    return [{"id": i, "uuid": u, "external_id": e, "attachments": list(a or []), "text": t, "created_on": c}
            for i, u, e, a, t, c in rows]


def _aware(dt) -> datetime:
    if isinstance(dt, str):
        from talkmaster.recordings.store import to_utc

        dt = to_utc(dt)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def sweep(*, now: datetime | None = None, fetch=fetch_messages) -> dict:
    """One pass. Returns {'read', 'kept', 'skipped', 'refused', 'measured', 'watermark'}."""
    from app.graph.tools import recordings
    from talkmaster.recordings import slots, store
    from talkmaster.recordings.slots import INBOX

    report = {"read": 0, "kept": 0, "skipped": 0, "refused": 0, "measured": 0, "watermark": None}
    paths = _operator_paths()
    if not paths:
        logger.debug("Recordings sweep: no operator number (ADMIN_PHONE)")
        return report
    owner = recordings._owner("whatsapp:" + paths[0])
    now = now or datetime.now(timezone.utc)
    with recordings._session() as db:
        mark = slots.sweep_watermark(db, owner)
        since = _aware(mark) if mark else now - _lookback()
        # only what is older than the grace period: the rest may still be on its way to the door,
        # and the watermark stays where it is, so the next run reads it
        rows = fetch(_org(), paths, since, BATCH, until=now - _grace())
        report["read"] = len(rows)
        known = store.known_external_ids(db, [r["external_id"] for r in rows if r.get("external_id")])
        new_ids, last_good = [], mark
        for r in rows:
            media = recordings.media_attachments(r["attachments"])
            eid = (r.get("external_id") or "").strip()
            if not media or (eid and eid in known):
                report["skipped"] += 1
                last_good = _aware(r["created_on"]).isoformat()
                continue
            ok = True
            for i, att in enumerate(media):
                key = f"{eid}#{i}" if eid and i else (eid or None)
                if key and store.find_by_external_id(db, key) is not None:
                    continue
                try:
                    ctype, _url = store.parse_attachment(att)
                    path = store.attachment_to_path(att, org=_org(), hosts=recordings._media_hosts())
                except store.AttachmentRefused as e:
                    # courier's copy is gone or was never there: nothing will bring it back
                    logger.info(f"Recordings sweep: an attachment was not taken: {e}")
                    report["refused"] += 1
                    continue
                try:
                    rec = store.ingest(db, owner, path, content_type=ctype, external_id=key,
                                       received_at=r["created_on"], caption=(r.get("text") or None),
                                       source="sweep", source_ref=att)
                    if rec.is_new:
                        slots.place(db, owner, rec, INBOX, attributed_by="pending")
                        new_ids.append(rec.id)
                        report["kept"] += 1
                    else:
                        report["skipped"] += 1
                except Exception as e:  # noqa: BLE001 - kept for the next run: the watermark stops here
                    db.rollback()
                    logger.warning(f"Recordings sweep: a recording could not be kept: {type(e).__name__}: {e}")
                    ok = False
                    break
            if not ok:
                break
            last_good = _aware(r["created_on"]).isoformat()
        if last_good and last_good != mark:
            slots.set_sweep_watermark(db, owner, last_good)
        report["watermark"] = last_good
        report["measured"] = _measure_pending(db)
    if report["kept"]:
        _tell(report["kept"], paths[0])
    return report


def _measure_pending(db) -> int:
    from talkmaster.recordings import measure

    done = 0
    for rec in measure.unmeasured(db)[:MEASURE_BATCH]:
        row = measure.measure_recording(db, rec)
        done += 1
        logger.info(f"Recordings sweep: measured a recording ({row.result_json[:40]})")
    return done


def _tell(count: int, phone: str) -> None:
    from app.graph.tools import recordings
    from app.graph.tools.talkprep_text import t

    channel = recordings._channel()
    if not channel:
        logger.warning("Recordings sweep: no recordings line (RECORDINGS_WUZAPI_CHANNEL / CONTACT_SYNC_WUZAPI_CHANNEL)")
        return
    recordings._tell(phone, t("rec_sweep_found", None, n=count), channel)


def main() -> None:
    try:
        report = sweep()
    except Exception as e:  # noqa: BLE001 - the next run tries again; a database blip is not a failure
        logger.warning(f"Recordings sweep: {type(e).__name__}: {e}")
        return
    if report["kept"] or report["measured"] or report["refused"]:
        logger.info(f"Recordings sweep: {report}")
    else:
        logger.debug(f"Recordings sweep: nothing new ({report['read']} read)")


if __name__ == "__main__":
    main()
