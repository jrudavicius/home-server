"""Interpret Mousehole 0.6.0's cached contact. Never display upstream free text."""

from dataclasses import dataclass
from datetime import datetime
import ipaddress


MAX_AGE = 2 * 300 + 10
CHECK = "Check the last response in Mousehole and the next scheduled contact."
REPAIRS = {
    "no session cookie": "Install the dedicated API session cookie in Mousehole.",
    "invalid session - other": "Check the dedicated session and replace its cookie if invalid.",
    "invalid session - asn mismatch": "Manage the existing session and add its ASN using this Proton exit address.",
    "invalid session - ip mismatch": "Create a dedicated API session with ASN locking and replace the cookie.",
    "incorrect session type - not allowed this function": "Enable Allow Session to set Dynamic Seedbox for the dedicated session.",
    "incorrect session type - non-api session": "Create a dedicated API session and replace the browser cookie.",
    "invalid session - invalid cookie": "Replace the invalid cookie from the dedicated API session.",
    "invalid session": "Replace the expired or revoked dedicated API session cookie.",
}


@dataclass(frozen=True)
class Verdict:
    title: str = "Authorization unconfirmed"
    action: str = CHECK
    at: float = 0
    ip: str = ""

    @property
    def accepted(self):
        return self.title == "Authorization accepted"


def timestamp(value):
    if not isinstance(value, str):
        return 0
    try:
        # Temporal emits RFC 9557 with an offset and a bracketed zone name.
        instant = datetime.fromisoformat(value.split("[", 1)[0].replace("Z", "+00:00"))
        return instant.timestamp() if instant.tzinfo else 0
    except (ValueError, OverflowError, OSError):
        return 0


def verdict(state, now):
    contact = state.get("lastMamContact") if isinstance(state, dict) else None
    if not isinstance(contact, dict):
        return Verdict()
    at = timestamp(contact.get("at"))
    if not 0 < at <= now:
        return Verdict()
    if now - at > MAX_AGE:
        return Verdict("Authorization stale", "Check Mousehole and the protected connection.", at)
    if contact.get("reached") is not True:
        return Verdict(action="Check the protected connection and the next scheduled contact.", at=at)
    update = contact.get("ipUpdate")
    if not isinstance(update, dict):
        return Verdict(action="Check the dedicated session cookie in Mousehole.", at=at)
    try:
        ip = str(ipaddress.IPv4Address(str(contact.get("ip"))))
    except ValueError:
        return Verdict(at=at)
    status, success, msg = update.get("httpStatus"), update.get("success"), update.get("msg")
    if not isinstance(msg, str) or state.get("hasCookie") is not True:
        return Verdict(at=at, ip=ip)
    if status == 200 and success is True and msg in ("Completed", "No change"):
        return Verdict("Authorization accepted", "Observe the subsequent tracker announce.", at, ip)
    if status == 429 and success is False and msg.strip().lower() == "last change too recent":
        return Verdict("Authorization throttled", "Wait for MaM’s hourly IP-change limit and the next automatic contact.", at, ip)
    if status == 403 and success is False:
        action = REPAIRS.get(msg.strip().lower(), "Check the dedicated API session, permission and ASN in Mousehole.")
        return Verdict("Authorization rejected", action, at, ip)
    return Verdict(at=at, ip=ip)
