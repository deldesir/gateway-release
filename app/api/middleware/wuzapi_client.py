"""
WuzAPI client — direct API calls for WhatsApp features not available via RapidPro.

Currently supports:
- Message reactions (emoji on existing messages)
- Mark as read
- Typing indicators (chat presence)
- Button messages (Quick Reply)
- Document sending (send_document)
- WhatsApp Status text (set_status)
- Audio, video and file sends that report the message id (send_audio, send_video, send_file):
  the recordings go back to their owner this way, as data: URIs, never as a web-served file

WuzAPI docs: /opt/iiab/wuzapi/API.md
"""

import os
import logging
import httpx

from app.api.middleware.wuzapi_token import get_wuzapi_token, invalidate_wuzapi_token

logger = logging.getLogger("ai-gateway.wuzapi")

WUZAPI_URL = os.getenv("WUZAPI_URL", "http://localhost:8095")

# wuzapi's HTTP server gives up writing after 120 s; a media upload to WhatsApp can be slow, so
# the client waits nearly that long, and never longer (a client still waiting after the server
# gave up could only report a send the server may or may not have made).
_WUZAPI_WRITE_TIMEOUT = 120.0


def _media_timeout() -> float:
    try:
        value = float(os.getenv("WUZAPI_MEDIA_TIMEOUT", "100"))
    except ValueError:
        value = 100.0
    return max(5.0, min(value, _WUZAPI_WRITE_TIMEOUT - 10.0))


class SendTimeout(Exception):
    """The bridge took the request and did not answer in time: the message may still arrive.
    The caller records the send as 'unknown' and never retries it (a retry would duplicate)."""


def _mask(phone: str) -> str:
    """A recipient in the log: the last four digits only."""
    digits = "".join(c for c in str(phone or "") if c.isdigit())
    return "***" + digits[-4:] if len(digits) > 4 else "***"


async def _post(path: str, payload: dict, timeout: float, feature: str, channel: str = ""):
    """POST to WuzAPI as the active WhatsApp channel's user.

    The token comes from the channel row RapidPro maintains (see wuzapi_token), so a
    re-claimed channel needs no configuration change. A 401 means the cached token
    is stale: re-read it once and retry. Returns the response, or None when no token
    is known (the feature is then reported as unavailable, not as an error).
    """
    token = await get_wuzapi_token(channel=channel)
    if not token:
        logger.warning(f"No WuzAPI token for the active WhatsApp channel — cannot {feature}")
        return None
    url = f"{WUZAPI_URL}{path}"
    for attempt in (1, 2):
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, json=payload, headers={"Authorization": token})
        if resp.status_code != 401 or attempt == 2:
            return resp
        invalidate_wuzapi_token()
        token = await get_wuzapi_token(force_refresh=True, channel=channel)
        if not token:
            return resp
        logger.info(f"WuzAPI refused the cached token; retrying {feature} with the channel's current token")
    return resp


async def send_reaction(
    phone: str,
    message_id: str,
    emoji: str = "👍",
) -> bool:
    """React to a WhatsApp message with an emoji.

    Args:
        phone: Recipient phone number (digits only, e.g. "15550104949").
        message_id: WhatsApp message ID to react to.
        emoji: Emoji to react with (default: 👍).

    Returns:
        True if the reaction was sent successfully.
    """
    payload = {"Phone": phone, "Body": emoji, "Id": message_id}

    try:
        resp = await _post("/chat/react", payload, 5.0, "send a reaction")
        if resp is None:
            return False
        if resp.status_code == 200:
            logger.info(f"Reaction {emoji} sent to {_mask(phone)} on msg {message_id}")
            return True
        else:
            logger.warning(f"WuzAPI react failed: {resp.status_code} {resp.text[:100]}")
            return False
    except Exception as e:
        logger.warning(f"WuzAPI react error: {e}")
        return False


async def mark_as_read(phone: str, message_id: str) -> bool:
    """Mark a message as read (blue ticks).

    Args:
        phone: Sender phone number.
        message_id: WhatsApp message ID to mark as read.

    Returns:
        True if successful.
    """
    payload = {"Id": message_id, "Chat": f"{phone}@s.whatsapp.net"}

    try:
        resp = await _post("/chat/markread", payload, 5.0, "mark as read")
        if resp is None:
            return False
        return resp.status_code == 200
    except Exception:
        return False


async def send_presence(
    phone: str,
    state: str = "composing",
) -> bool:
    """Send chat presence indicator (typing/paused) via WuzAPI.

    ADR-011 T2: Shows "typing..." in WhatsApp while L2 commands process.
    Call this BEFORE the API request, then let WhatsApp auto-clear it
    when the response message is sent.

    Args:
        phone: Recipient phone number (digits only).
        state: "composing" for typing, "paused" to clear.

    Returns:
        True if successful.
    """
    payload = {"Phone": phone, "State": state}

    try:
        resp = await _post("/chat/presence", payload, 3.0, "send presence")
        if resp is None:
            return False
        return resp.status_code == 200
    except Exception:
        return False


async def send_buttons(
    phone: str,
    content: str,
    buttons: list[dict],
    footer: str = "",
) -> bool:
    """Send a WhatsApp message with Quick Reply buttons via WuzAPI.

    Uses /chat/send/buttons (ADR-011 Finding 2 fix — was dead /chat/send/template).
    Source: wuzapi/handlers.go:1976-2225 (SendButtons handler).

    Args:
        phone: Recipient phone number (digits only, e.g. "15550105893").
        content: Message body text.
        buttons: List of {"DisplayText": "text"} dicts.
                 Max 3 buttons per WhatsApp constraints.
                 Legacy format {"Type": "quickreply"} is accepted but ignored.
        footer: Optional footer text (max 60 chars recommended).

    Returns:
        True if sent successfully.

    CRITICAL: The button's DisplayText is BOTH the label shown on the button AND
    the exact text WhatsApp sends as a message when the user taps it.
    It MUST match a RiveBot trigger in _common/admin.rive exactly (case-insensitive).
    """
    # Convert to SendButtons handler format (handlers.go:1978-1988).
    # Handler accepts: type, title (or text/buttonText fallback), id (or buttonId).
    formatted_buttons = []
    for b in buttons[:3]:
        title = b.get("DisplayText", b.get("title", ""))
        formatted_buttons.append({
            "type": "reply",
            "title": title,
            "id": b.get("Id", b.get("id", title)),
        })

    payload = {
        "Phone": phone,
        "Body": content,   # SendButtons expects "Body" not "Content"
        "Footer": footer,
        "Buttons": formatted_buttons,
    }

    try:
        resp = await _post("/chat/send/buttons", payload, 5.0, "send buttons")
        if resp is None:
            return False
        if resp.status_code == 200:
            labels = [b["title"] for b in formatted_buttons]
            logger.info(f"Button message sent to {_mask(phone)}: {labels}")
            return True
        else:
            logger.warning(f"WuzAPI button send failed: {resp.status_code} {resp.text[:200]}")
            return False
    except Exception as e:
        logger.warning(f"WuzAPI button send error: {e}")
        return False


async def send_document(
    phone: str,
    document_b64: str,
    filename: str,
    channel: str = "",
    mime_type: str = "",
) -> bool:
    """Send a document via WuzAPI.

    Args:
        phone: Recipient phone number (digits only).
        document_b64: Base64 encoded document content, prefixed with MIME type.
            Example: "data:application/pdf;base64,JVBERi0xLjQK..."
        filename: Name of the file (e.g. "report.csv").

    Returns:
        True if sent successfully.
    """
    payload = {
        "Phone": phone,
        "FileName": filename,
        "Document": document_b64,
    }
    if mime_type:
        # WuzAPI no longer reads the type out of a data: URI; without it the
        # phone gets a document it cannot open.
        payload["MimeType"] = mime_type

    try:
        resp = await _post("/chat/send/document", payload, 30.0, "send a document", channel=channel)
        if resp is None:
            return False
        if resp.status_code == 200:
            logger.info(f"Document {filename} sent to {_mask(phone)}")
            return True
        else:
            logger.warning(f"WuzAPI send document failed: {resp.status_code} {resp.text[:200]}")
            return False
    except Exception as e:
        logger.warning(f"WuzAPI send document error: {e}")
        return False


async def send_contact_card(
    phone: str,
    name: str,
    vcard: str,
    channel: str = "",
) -> bool:
    """Send a native WhatsApp contact card.

    Renders as a tappable card the recipient can add straight to their address
    book — better than a .vcf attachment for a single contact, since it needs no
    file manager. Use send_document for a whole directory.

    Args:
        phone: Recipient phone number (digits only).
        name: Display name shown on the card.
        vcard: A complete BEGIN:VCARD…END:VCARD block.

    Returns:
        True if sent successfully.
    """
    payload = {"Phone": phone, "Name": name, "Vcard": vcard}

    try:
        resp = await _post("/chat/send/contact", payload, 30.0, "send a contact card", channel=channel)
        if resp is None:
            return False
        if resp.status_code == 200:
            logger.info(f"Contact card sent to {_mask(phone)}")
            return True
        logger.warning(f"WuzAPI send contact failed: {resp.status_code} {resp.text[:200]}")
        return False
    except Exception as e:
        logger.warning(f"WuzAPI send contact error: {e}")
        return False


async def set_status(
    text: str,
) -> bool:
    """Set the WhatsApp account's text status via WuzAPI.

    Args:
        text: Status text to display.

    Returns:
        True if set successfully.
    """
    payload = {
        "Body": text,
    }

    try:
        resp = await _post("/status/set/text", payload, 10.0, "set the status")
        if resp is None:
            return False
        if resp.status_code == 200:
            logger.info(f"WhatsApp status set to: {text}")
            return True
        else:
            logger.warning(f"WuzAPI set status failed: {resp.status_code} {resp.text[:200]}")
            return False
    except Exception as e:
        logger.warning(f"WuzAPI set status error: {e}")
        return False


async def send_text(phone: str, text: str, channel: str = "") -> bool:
    """Send a plain text message via WuzAPI (/chat/send/text), from `channel` when given."""
    try:
        resp = await _post("/chat/send/text", {"Phone": phone, "Body": text}, 10.0, "send text", channel=channel)
    except httpx.HTTPError as e:
        logger.warning(f"send text failed: {e}")
        return False
    return bool(resp) and resp.status_code == 200


async def send_list(phone: str, text: str, sections: list[dict], button_text: str = "Chwazi") -> bool:
    """Send a WhatsApp list message via WuzAPI (/chat/send/list): sections of rows, each row
    {"title", "desc", "RowId"}; the RowId comes back as the person's reply. Ten rows at most."""
    kept, n = [], 0
    for sec in sections:
        rows = []
        for r in sec.get("rows") or []:
            if n >= 10:
                break
            rows.append({"title": r.get("title", "")[:24], "desc": r.get("desc", "")[:72], "RowId": str(r.get("RowId") or r.get("title", ""))})
            n += 1
        if rows:
            kept.append({"title": sec.get("title", "")[:24], "rows": rows})
    payload = {"Phone": phone, "ButtonText": button_text[:20], "Desc": text, "Sections": kept}
    try:
        resp = await _post("/chat/send/list", payload, 10.0, "send list")
    except httpx.HTTPError as e:
        logger.warning(f"send list failed: {e}")
        return False
    return bool(resp) and resp.status_code == 200



# ── Media that report the message id ─────────────────────────────────────────


def _data_uri(payload_b64: str, mime: str) -> str:
    """'data:<mime>;base64,<b64>' with no whitespace in it (wuzapi refuses CR and spaces)."""
    value = "".join(str(payload_b64 or "").split())
    if value.startswith("data:"):
        return value
    return f"data:{mime};base64,{value}"


async def _send_media(path: str, payload: dict, feature: str, channel: str, phone: str):
    """POST one media message from `channel` and return wuzapi's message id ("" when it gave
    none), or None when it was not sent. A timeout after the request left raises SendTimeout.

    `channel` is required: a send that falls back to the gateway's default WhatsApp pin could
    leave from another line, so an empty one is refused here."""
    if not (channel or "").strip():
        logger.warning(f"No channel given — will not {feature} (the default line is never used for media)")
        return None
    try:
        resp = await _post(path, payload, _media_timeout(), feature, channel=channel)
    except httpx.ConnectTimeout as e:   # nothing reached the bridge: a plain failure
        logger.warning(f"WuzAPI {feature}: could not connect: {e}")
        return None
    except httpx.TimeoutException as e:
        logger.warning(f"WuzAPI {feature} to {_mask(phone)}: no answer in time; the message may still arrive")
        raise SendTimeout(str(e)) from e
    except httpx.HTTPError as e:
        logger.warning(f"WuzAPI {feature} error: {e}")
        return None
    if resp is None:
        return None
    if resp.status_code != 200:
        logger.warning(f"WuzAPI {feature} failed: {resp.status_code} {resp.text[:200]}")
        return None
    try:
        data = resp.json() or {}
    except ValueError:
        data = {}
    msg_id = str(((data.get("data") or {}) if isinstance(data, dict) else {}).get("Id") or "")
    logger.info(f"WuzAPI {feature}: sent to {_mask(phone)}")
    return msg_id


async def send_audio(
    phone: str,
    audio_b64: str,
    *,
    channel: str,
    seconds: int = 0,
    ptt: bool = True,
    mime_type: str = "audio/ogg; codecs=opus",
):
    """Send audio (by default a voice note: Opus in Ogg, push-to-talk) as a data: URI.

    Args:
        phone: Recipient phone number (digits only).
        audio_b64: The audio as base64, or a whole 'data:audio/...;base64,...' URI.
        channel: The WhatsApp line to send from (a channel UUID or number). Required.
        seconds: The length WhatsApp shows on the note.

    Returns:
        wuzapi's message id ("" if it gave none) when sent, None when not.

    Raises:
        SendTimeout: the bridge did not answer in time; record it as unknown, never retry.
    """
    data_uri = _data_uri(audio_b64, "audio/ogg")
    if not data_uri.startswith("data:audio/"):
        logger.warning("send_audio: not an audio data URI — not sent")
        return None
    payload = {"Phone": phone, "Audio": data_uri, "ptt": bool(ptt), "mimetype": mime_type,
               "Seconds": max(0, min(int(round(seconds or 0)), 2**32 - 1))}
    return await _send_media("/chat/send/audio", payload, "send audio", channel, phone)


async def send_video(
    phone: str,
    video_b64: str,
    *,
    channel: str,
    caption: str = "",
    mime_type: str = "video/mp4",
):
    """Send a video as a data: URI; returns the message id ("" if none given) or None.
    Raises SendTimeout as send_audio does."""
    data_uri = _data_uri(video_b64, mime_type.split(";")[0].strip() or "video/mp4")
    if not data_uri.startswith("data:video/"):
        logger.warning("send_video: not a video data URI — not sent")
        return None
    payload = {"Phone": phone, "Video": data_uri, "Caption": caption, "MimeType": mime_type}
    return await _send_media("/chat/send/video", payload, "send video", channel, phone)


async def send_file(
    phone: str,
    data_b64: str,
    filename: str,
    *,
    channel: str,
    mime_type: str,
):
    """Send a file untouched, as a document (an original recording, say); returns the message
    id ("" if none given) or None. Raises SendTimeout as send_audio does."""
    payload = {"Phone": phone, "FileName": filename, "Document": _data_uri(data_b64, mime_type),
               "MimeType": mime_type}
    return await _send_media("/chat/send/document", payload, "send a file", channel, phone)
