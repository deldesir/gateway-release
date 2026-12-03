"""The fleet as a source of the cockpit.

The hub's nightly check writes a short digest and hands it to this box, where it is
delivered through the assistant's notification path. This module reads that same text
(`FLEET_DIGEST_PATH`, default /var/lib/fleet/latest-digest.txt) for the Radar, the daily
brief and Home, so the fleet speaks through the one voice the operator already reads: no
message of its own, no credential, no network. Stdlib only.

A critical finding is notable (the Radar's digest fires once when the set changes, as for
every other source). A digest older than `FLEET_DIGEST_STALE_HOURS` is notable too: the
hub's check did not arrive. Warnings are read on the page; they are not a bell.
"""

import os
import re
from datetime import datetime, timezone
from pathlib import Path

DIGEST_PATH = os.getenv("FLEET_DIGEST_PATH", "/var/lib/fleet/latest-digest.txt")
STALE_HOURS = int(os.getenv("FLEET_DIGEST_STALE_HOURS", "30"))

_HEAD = re.compile(r"^Fleet (?P<when>.+?): (?P<summary>.+)$")
_RELEASE = re.compile(r"^Release: (?P<release>\S+)")
_BOX = re.compile(r"^- (?P<level>[A-Z]+) (?P<id>\S+) (?P<alias>\S+)(?: \((?P<label>.*)\))?: ?(?P<facts>.*)$")
_FINDING = re.compile(r"^\s+· (?P<level>[A-Z]+): (?P<text>.+)$")
_CRITICAL = ("CRIT", "DOWN")


def parse(text: str) -> dict:
    """The digest's lines as data: the headline, the release, each machine with its
    findings. Lines that fit no shape are ignored."""
    info = {"when": "", "summary": "", "release": "", "boxes": []}
    box = None
    for raw in text.splitlines():
        m = _HEAD.match(raw)
        if m and not info["when"]:
            info["when"], info["summary"] = m.group("when").strip(), m.group("summary").strip()
            continue
        m = _RELEASE.match(raw)
        if m:
            info["release"] = m.group("release")
            continue
        m = _BOX.match(raw)
        if m:
            box = {"level": m.group("level"), "id": m.group("id"), "alias": m.group("alias"), "findings": []}
            info["boxes"].append(box)
            continue
        m = _FINDING.match(raw)
        if m and box is not None:
            box["findings"].append({"level": m.group("level"), "text": m.group("text").strip()})
    return info


def _short(text: str) -> str:
    """The finding without its remedy or its numbers: stable from one morning to the next."""
    head = re.split(r"[;(]|: ", text, maxsplit=1)[0].strip().rstrip(".:")
    return head[:80]


def read(path: str | None = None, now: datetime | None = None) -> dict | None:
    """The digest on disk, parsed, with its age; None when there is none."""
    p = Path(path or DIGEST_PATH)
    try:
        text = p.read_text()
        mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None
    info = parse(text)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    info["age_h"] = max((now - mtime).total_seconds() / 3600, 0.0)
    info["stale"] = info["age_h"] > STALE_HOURS
    info["crit"] = [(b["id"], b["alias"], _short(f["text"])) for b in info["boxes"]
                    for f in b["findings"] if f["level"] in _CRITICAL]
    info["crit"] += [(b["id"], b["alias"], "does not answer") for b in info["boxes"]
                     if b["level"] in _CRITICAL and not any(f["level"] in _CRITICAL for f in b["findings"])]
    info["warn"] = [(b["id"], b["alias"], _short(f["text"])) for b in info["boxes"]
                    for f in b["findings"] if f["level"] not in _CRITICAL]
    return info


def facts(info: dict | None) -> list[str]:
    """What is notable: a critical finding, or a digest that did not arrive."""
    if not info:
        return []
    out = [f"fleet:crit:{bid}:{what}" for bid, _, what in info["crit"]]
    if info["stale"]:
        out.append("fleet:stale")
    return out


def summary(info: dict | None) -> str | None:
    """One line: the digest's own summary, the release, and whether it is stale."""
    if not info:
        return None
    parts = [info["summary"] or f"{len(info['boxes'])} machines"]
    if info["release"]:
        parts.append(f"release {info['release'].split('-')[-1] if '-' in info['release'] else info['release']}")
    if info["stale"]:
        parts.append(f"the hub's check has not arrived for {int(info['age_h'])} h")
    return " · ".join(parts)


def radar_lines(info: dict | None) -> list[str]:
    """The Radar's fleet section: the summary, then what is critical, then what warns."""
    if not info:
        return ["- *(no fleet digest on this box)*"]
    lines = [f"- {info['when']} · {summary(info)}"]
    for bid, alias, what in info["crit"]:
        lines.append(f"- ❌ **{alias}** ({bid}): {what}")
    seen = set()
    for bid, alias, what in info["warn"]:
        if (bid, what) in seen:
            continue
        seen.add((bid, what))
        lines.append(f"- ⚠️ {alias}: {what}")
    if info["stale"]:
        lines.append(f"- ⏰ **the hub's check has not arrived** for {int(info['age_h'])} h")
    return lines


def brief_line(info: dict | None) -> str | None:
    """One line for the daily brief and Home; None when there is no digest."""
    if not info:
        return None
    line = f"🚐 Fleet: {summary(info)}"
    if info["crit"]:
        line += " — " + "; ".join(f"{alias}: {what}" for _, alias, what in info["crit"][:3])
    return line


def wants_him(info: dict | None) -> bool:
    """Whether the fleet alone makes the morning meaningful: something critical, or silence."""
    return bool(info and (info["crit"] or info["stale"]))
