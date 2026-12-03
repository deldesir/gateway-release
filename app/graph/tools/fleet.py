"""The fleet, read from chat: what the hub's nightly check said.

Two read tools for the operator's persona. They read the digest the hub hands to this box
(see app/jobs/fleet_digest.py): no key, no network, nothing of the fleet's can be changed
from here. Pressing a button of the fleet (check, restart, pause, resume) is a signed-in
person's on the fleet page, by rule: a key presses nothing.

Env:
  FLEET_DIGEST_PATH    the digest (default /var/lib/fleet/latest-digest.txt)
  FLEET_CONSOLE_URL    optional: the fleet page's address, named in the answers
"""
from __future__ import annotations

import os

from app.jobs import fleet_digest

_ICON = {"OK": "✅", "WARN": "⚠️", "CRIT": "❌", "DOWN": "❌", "STALE": "⏰"}


def _page() -> str:
    url = os.getenv("FLEET_CONSOLE_URL", "").strip()
    return f"the fleet page ({url})" if url else "the fleet page"


def _match(box: dict, wanted: str) -> bool:
    w = wanted.strip().lower()
    return not w or w in box["id"].lower() or w in box["alias"].lower()


def fleet_status(args: dict | None = None) -> str:
    """The state of the fleet, or of one machine, as the hub's last check saw it."""
    info = fleet_digest.read()
    if not info:
        return "No fleet digest on this box yet: the hub's check has not handed one over."
    wanted = str((args or {}).get("box") or "")
    lines = [f"Fleet, {info['when']}: {fleet_digest.summary(info)}."]
    if info["stale"]:
        lines.append(f"⏰ The hub's check has not arrived for {int(info['age_h'])} h; what follows is the last one.")
    boxes = [b for b in info["boxes"] if _match(b, wanted)]
    if wanted and not boxes:
        return f"No machine of the fleet is called {wanted!r}. Machines: " + ", ".join(b["alias"] for b in info["boxes"]) + "."
    for b in boxes:
        findings = [fleet_digest._short(f["text"]) for f in b["findings"]]
        line = f"{_ICON.get(b['level'], '•')} {b['alias']} ({b['id']}): {b['level'].lower()}"
        if findings:
            line += " — " + "; ".join(dict.fromkeys(findings))
        lines.append(line)
    lines.append(f"To check, restart or pause a machine, press on {_page()}.")
    return "\n".join(lines)


def fleet_needs(args: dict | None = None) -> str:
    """What the fleet needs the operator for: critical findings first, then warnings."""
    info = fleet_digest.read()
    if not info:
        return "No fleet digest on this box yet: the hub's check has not handed one over."
    lines = []
    if info["stale"]:
        lines.append(f"⏰ The hub's check has not arrived for {int(info['age_h'])} h. Is the laptop on?")
    for bid, alias, what in info["crit"]:
        lines.append(f"❌ {alias} ({bid}): {what}")
    seen = set()
    for bid, alias, what in info["warn"]:
        if (bid, what) in seen:
            continue
        seen.add((bid, what))
        lines.append(f"⚠️ {alias}: {what}")
    if not lines:
        return f"Nothing wants you: {fleet_digest.summary(info)} ({info['when']})."
    lines.append(f"Press on {_page()}; nothing is pressed from here.")
    return "\n".join(lines)
