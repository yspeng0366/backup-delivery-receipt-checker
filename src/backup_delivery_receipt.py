"""Offline pure-function audit of a backup delivery evidence chain.

A generated backup is not an uploaded backup, an uploaded backup is not a
notified recipient, and a notification is not a received backup.  This module
classifies one evidence record (or a batch) into a verdict without any
network, filesystem, or clock access: every fact it uses comes from the
record itself.

Public API:
    check_record(record) -> {"backup_id", "verdict", "reasons"}
    summarize(records)   -> {"total", "counts", "blocking", "truncated"}
                            ("truncated" is True when the input iterable
                            raised mid-iteration and the batch is partial)

Verdicts:
    delivered                full chain of evidence, in order
    generated_not_uploaded   generated, but no upload evidence
    uploaded_not_notified    upload evidence, but no notification
    link_expired_before_ack  acknowledgement at/after link expiry
    approval_blocked         approval pending/timeout and not uploaded
    inconsistent_evidence    evidence contradicts itself
    insufficient_evidence    key evidence missing or malformed

Iron rules: generation alone never yields ``delivered``; missing key
evidence never yields ``delivered``; a pending/timed-out approval with no
upload is ``approval_blocked``, not a generic failure.
"""

from __future__ import annotations

import datetime as _dt
import re as _re

VERDICTS = (
    "delivered",
    "generated_not_uploaded",
    "uploaded_not_notified",
    "link_expired_before_ack",
    "approval_blocked",
    "inconsistent_evidence",
    "insufficient_evidence",
)

_ALLOWED_FIELDS = frozenset(
    {
        "backup_id",
        "generated_at",
        "size_bytes",
        "expected_size_bytes",
        "uploaded_at",
        "upload_receipt_present",
        "link_expires_at",
        "notified_at",
        "ack_at",
        "ack_required",
        "approval_state",
    }
)

_TIME_FIELDS = ("generated_at", "uploaded_at", "link_expires_at", "notified_at", "ack_at")
_APPROVAL_STATES = ("approved", "pending", "timeout", "none")


def _parse_time(value):
    """Return (datetime|None, ok).  None input is (None, True): absent.

    Naive timestamps are read as UTC.  Anything unparseable or not a
    string is (None, False).
    """
    if value is None:
        return None, True
    if not isinstance(value, str) or not value:
        return None, False
    text = value
    # Strict shape so the verdict does not depend on the Python version's
    # fromisoformat leniency: YYYY-MM-DDTHH:MM:SS[.fraction][Z|+HH:MM]
    if not _re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{3}|\.[0-9]{6})?([Zz]|[+-][0-9]{2}:[0-9]{2})?",
        text,
    ):
        return None, False
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = _dt.datetime.fromisoformat(text)
    except (ValueError, OverflowError):
        return None, False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_dt.timezone.utc)
    return parsed, True


def _valid_size(value):
    """A size is absent (None) or a non-negative int; bool is not an int."""
    if value is None:
        return True
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _result(backup_id, verdict, reasons):
    return {"backup_id": backup_id, "verdict": verdict, "reasons": list(reasons)}


def check_record(record):
    """Classify one backup delivery evidence record.  Never raises."""
    if not isinstance(record, dict):
        return _result(None, "insufficient_evidence", ["record is not an object"])

    backup_id = record.get("backup_id")
    if not isinstance(backup_id, str) or not backup_id.strip():
        backup_id = None

    # Unknown fields are rejected without echoing their names back.
    try:
        keys = list(record.keys())
    except Exception:
        return _result(backup_id, "insufficient_evidence", ["record keys unreadable"])
    if any(not isinstance(k, str) or k not in _ALLOWED_FIELDS for k in keys):
        return _result(backup_id, "insufficient_evidence", ["unknown fields present"])

    if backup_id is None:
        return _result(None, "insufficient_evidence", ["backup_id missing or invalid"])

    receipt = record.get("upload_receipt_present", False)
    ack_required = record.get("ack_required", False)
    if not isinstance(receipt, bool) or not isinstance(ack_required, bool):
        return _result(backup_id, "insufficient_evidence", ["boolean field has wrong type"])

    approval = record.get("approval_state", "none")
    if not isinstance(approval, str) or approval not in _APPROVAL_STATES:
        return _result(backup_id, "insufficient_evidence", ["approval_state invalid"])

    size = record.get("size_bytes")
    expected = record.get("expected_size_bytes")
    if not _valid_size(size) or not _valid_size(expected):
        return _result(backup_id, "insufficient_evidence", ["size field invalid"])

    times = {}
    for field in _TIME_FIELDS:
        parsed, ok = _parse_time(record.get(field))
        if not ok:
            return _result(
                backup_id, "insufficient_evidence", ["timestamp field malformed"]
            )
        times[field] = parsed

    generated = times["generated_at"]
    uploaded = times["uploaded_at"]
    expires = times["link_expires_at"]
    notified = times["notified_at"]
    ack = times["ack_at"]

    if generated is None:
        return _result(backup_id, "insufficient_evidence", ["generated_at missing"])
    if expected is not None and size is None:
        return _result(
            backup_id,
            "insufficient_evidence",
            ["expected_size_bytes given but size_bytes missing"],
        )

    upload_evidence = uploaded is not None or receipt

    # --- contradictions -------------------------------------------------
    problems = []
    if size is not None and expected is not None and size != expected:
        problems.append("size_bytes does not match expected_size_bytes")
    if uploaded is not None and not receipt:
        problems.append("uploaded_at present but upload receipt absent")
    if notified is not None and not upload_evidence:
        problems.append("notified_at present but no upload evidence")
    if ack is not None and notified is None:
        problems.append("ack_at present but notified_at missing")
    if approval in ("pending", "timeout") and upload_evidence:
        problems.append("approval not granted but upload evidence present")
    ordered = [
        ("generated_at", generated),
        ("uploaded_at", uploaded),
        ("notified_at", notified),
        ("ack_at", ack),
    ]
    present = [(name, t) for name, t in ordered if t is not None]
    for (name_a, t_a), (name_b, t_b) in zip(present, present[1:]):
        if t_b < t_a:
            problems.append("timestamp order inverted: %s before %s" % (name_b, name_a))
    if expires is not None and notified is not None and expires <= notified:
        problems.append("link already expired when notification was sent")
    if problems:
        return _result(backup_id, "inconsistent_evidence", problems)

    # --- chain position ---------------------------------------------------
    if not upload_evidence:
        if approval in ("pending", "timeout"):
            return _result(
                backup_id,
                "approval_blocked",
                ["approval %s and backup not uploaded" % approval],
            )
        return _result(
            backup_id, "generated_not_uploaded", ["no upload evidence"]
        )
    if notified is None:
        return _result(
            backup_id, "uploaded_not_notified", ["uploaded but not notified"]
        )
    if ack is not None and expires is not None and ack >= expires:
        return _result(
            backup_id,
            "link_expired_before_ack",
            ["acknowledgement at or after link expiry"],
        )
    if ack_required and ack is None:
        return _result(
            backup_id,
            "insufficient_evidence",
            ["ack required but ack_at missing"],
        )
    return _result(backup_id, "delivered", [])


def summarize(records):
    """Aggregate verdicts over a batch.  Dirty input never raises.

    ``blocking`` lists every non-delivered record as
    ``{"backup_id": ..., "verdict": ...}`` in input order.
    """
    counts = {verdict: 0 for verdict in VERDICTS}
    blocking = []
    total = 0
    if isinstance(records, (str, bytes, dict)) or records is None:
        return {"total": 0, "counts": counts, "blocking": blocking, "truncated": False}
    try:
        iterator = iter(records)
    except TypeError:
        return {"total": 0, "counts": counts, "blocking": blocking, "truncated": False}
    truncated = False
    while True:
        try:
            record = next(iterator)
        except StopIteration:
            break
        except Exception:
            # A source that raises mid-iteration: stop, keep what we have,
            # and say so instead of propagating.
            truncated = True
            break
        total += 1
        outcome = check_record(record)
        counts[outcome["verdict"]] += 1
        if outcome["verdict"] != "delivered":
            blocking.append(
                {"backup_id": outcome["backup_id"], "verdict": outcome["verdict"]}
            )
    return {"total": total, "counts": counts, "blocking": blocking, "truncated": truncated}
