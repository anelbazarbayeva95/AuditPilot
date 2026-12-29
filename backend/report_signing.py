"""HMAC signatures for finished reports, so the PDF endpoint renders only real ones.

The Results page holds the finished report in the browser and sends it back
to POST /report/pdf/full to get a PDF. That keeps PDF export working after
the server has dropped the job (expired, or the instance scaled to zero),
but without a check anyone could post invented scores and get back an
official-looking AuditPilot PDF. So every report this server finishes is
signed, and the PDF endpoint refuses one whose signature doesn't verify.

The key comes from REPORT_SIGNING_KEY. Without it, a random key is made at
startup: signing still works, but reports from before a restart can no
longer be exported, so production sets the variable (deploy/cloud-run.sh
stores one in Secret Manager).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets

from models.schemas import StructuredAuditReport

logger = logging.getLogger(__name__)

_ENV_KEY = os.environ.get("REPORT_SIGNING_KEY", "").strip()
if _ENV_KEY:
    _KEY = _ENV_KEY.encode()
else:
    _KEY = secrets.token_bytes(32)
    logger.warning(
        "startup.report_signing_key=ephemeral (REPORT_SIGNING_KEY unset: PDFs of reports "
        "finished before a restart will be refused)"
    )


def _canonical(value):
    """The report's JSON data in a form a trip through a browser can't change.

    JavaScript has one number type, so JSON.stringify writes 48.0 as 48. In a
    typed field pydantic turns that back into 48.0, but in a free-form dict
    (raw_data) it stays an int, and a signature over the raw serialization
    then fails for a report nobody changed. JavaScript also moves keys that
    look like integers to the front of an object. So integral floats become
    ints and keys are sorted. Neither changes what the report says.
    """
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _canonical(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return value


def _digest(report: StructuredAuditReport, key: bytes) -> str:
    # Signed with the signature blanked, so a report that went to the browser
    # and came back verifies as long as no field changed. Extra fields the
    # browser adds are dropped on parse and don't affect it.
    data = _canonical(report.model_copy(update={"signature": None}).model_dump(mode="json"))
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def sign_report(report: StructuredAuditReport, key: bytes | None = None) -> StructuredAuditReport:
    """Return a copy of `report` carrying its signature."""
    return report.model_copy(update={"signature": _digest(report, key or _KEY)})


def verify_report(report: StructuredAuditReport, key: bytes | None = None) -> bool:
    """True when `report` carries a signature this server made over exactly this content."""
    if not report.signature:
        return False
    return hmac.compare_digest(report.signature, _digest(report, key or _KEY))


def _text_digest(text: str, purpose: str, key: bytes) -> str:
    # The purpose is part of what's signed, so a signature made for one use
    # (a chat context) can't be replayed as another.
    return hmac.new(key, f"{purpose}\n{text}".encode(), hashlib.sha256).hexdigest()


def sign_text(text: str, purpose: str, key: bytes | None = None) -> str:
    """Signature over `text` for one named use, e.g. a report chat's digest."""
    return _text_digest(text, purpose, key or _KEY)


def verify_text(text: str, signature: str | None, purpose: str, key: bytes | None = None) -> bool:
    """True when `signature` is this server's signature over exactly `text`, for `purpose`."""
    if not signature:
        return False
    return hmac.compare_digest(signature, _text_digest(text, purpose, key or _KEY))
