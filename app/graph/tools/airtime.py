"""The prepaid-credit ledger, as the directory line sees it.

The ledger is a small app on the employer-side site: requests for phone credit, the handset that
dials them, the carrier's confirmations, the caps. A colleague's credit request on the directory
line becomes a request there; the operator approves or refuses it; the handset dials; the carrier's
SMS completes it; this module reads the outcome back. Everything here is HTTP with a token. The
ledger keeps every guard (kill switch, caps, allowlist, one dial at a time) and this side never
dials anything.

Settings, machine-local (`.env.local`): `AIRTIME_SITE_URL` (empty: the feature is off and the menu
does not offer credit), `AIRTIME_API_KEY` and `AIRTIME_API_SECRET` (the ledger's gateway user),
`AIRTIME_SITE_NAME` (optional: the site to name in the Host header when several share an address),
`AIRTIME_COUNTRY_CODE` and `AIRTIME_LOCAL_DIGITS` (how a local line number looks: default 509, 8).
"""

from __future__ import annotations

import os

import requests
from loguru import logger

TIMEOUT = 8


def enabled() -> bool:
    return bool(os.getenv("AIRTIME_SITE_URL", "").strip() and os.getenv("AIRTIME_API_KEY", "").strip())


def local_number(text: str) -> str:
    """A line number as the ledger keys it: the local digits alone, '' when it is not one.
    Accepts the country code with or without a plus or a 00 prefix."""
    digits = "".join(c for c in str(text or "") if c.isdigit())
    cc, n = os.getenv("AIRTIME_COUNTRY_CODE", "509"), int(os.getenv("AIRTIME_LOCAL_DIGITS", "8"))
    for prefix in ("00" + cc, cc):
        if len(digits) == len(prefix) + n and digits.startswith(prefix):
            return digits[len(prefix):]
    return digits if len(digits) == n else ""


def fmt_amount(amount, currency: str = "") -> str:
    """'100 HTG', '12.50 HTG'."""
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return f"{amount} {currency}".strip()
    shown = str(int(value)) if value.is_integer() else f"{value:.2f}"
    return f"{shown} {currency}".strip()


def _call(method: str, fn: str, **params) -> dict:
    """One call of the ledger's gateway API. Its answer, or {"ok": False, "error": ...}: the
    dialog must answer whatever the network does, so nothing here raises."""
    url = os.getenv("AIRTIME_SITE_URL", "").rstrip("/") + f"/api/method/airtime.gateway.{fn}"
    headers = {"Authorization": f"token {os.getenv('AIRTIME_API_KEY', '')}:{os.getenv('AIRTIME_API_SECRET', '')}",
               "Accept": "application/json"}
    site = os.getenv("AIRTIME_SITE_NAME", "").strip()
    if site:
        headers["Host"] = site
        headers["X-Frappe-Site-Name"] = site
    try:
        if method == "GET":
            r = requests.get(url, headers=headers, params=params, timeout=TIMEOUT)
        else:
            r = requests.post(url, headers=headers, json=params, timeout=TIMEOUT)
        if r.status_code >= 400:
            logger.warning(f"[airtime] {fn} -> HTTP {r.status_code}")
            return {"ok": False, "error": f"ledger answered HTTP {r.status_code}"}
        data = r.json()
        msg = data.get("message") if isinstance(data, dict) else None
        if not isinstance(msg, dict):
            return {"ok": False, "error": "unexpected answer from the ledger"}
        return msg
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[airtime] {fn} failed: {type(exc).__name__}")
        return {"ok": False, "error": "ledger unreachable"}


def options() -> dict:
    """{"ok", "amounts": [...], "currency", "max_amount", "monthly_cap", "kill_switch"}."""
    return _call("GET", "options")


def create_request(number: str, amount, ticket, requested_by: str = "", note: str = "") -> dict:
    return _call("POST", "create_request", number=number, amount=amount, ticket=str(ticket or ""),
                 requested_by=requested_by, note=note)


def approve(ticket) -> dict:
    return _call("POST", "approve_request", ticket=str(ticket))


def refuse(ticket, note: str = "") -> dict:
    return _call("POST", "refuse_request", ticket=str(ticket), note=note)


def pending() -> dict:
    return _call("GET", "pending")


def outcomes() -> dict:
    return _call("GET", "outcomes")


def mark_notified(name: str, status: str) -> dict:
    return _call("POST", "mark_notified", name=name, status=status)
