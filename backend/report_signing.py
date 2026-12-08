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


def _digest(report: StructuredAuditReport, key: bytes) -> str:
    # Signed over pydantic's own serialization with the signature blanked, so
    # a report that went to the browser as JSON and came back verifies as
    # long as no field changed. Extra fields the browser adds are dropped on
    # parse and don't affect it.
    payload = report.model_copy(update={"signature": None}).model_dump_json().encode()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def sign_report(report: StructuredAuditReport, key: bytes | None = None) -> StructuredAuditReport:
    """Return a copy of `report` carrying its signature."""
    return report.model_copy(update={"signature": _digest(report, key or _KEY)})


def verify_report(report: StructuredAuditReport, key: bytes | None = None) -> bool:
    """True when `report` carries a signature this server made over exactly this content."""
    if not report.signature:
        return False
    return hmac.compare_digest(report.signature, _digest(report, key or _KEY))
