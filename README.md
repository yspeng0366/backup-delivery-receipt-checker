# backup-delivery-receipt-checker

Offline, pure-function audit of a **backup delivery evidence chain**.

A generated backup is not an uploaded backup. An uploaded backup is not a
notified recipient. A notification is not a received backup. Backup jobs
routinely report success at the first step while a later step silently
failed — the archive exists, but the upload was blocked on an approval
nobody granted, or the download link expired before anyone acknowledged
it. This checker takes the evidence each step left behind and classifies
the record, so "the backup ran" stops being confused with "the backup
was delivered".

No network, no filesystem, no clock: every fact comes from the record
itself. Python standard library only.

## Usage

```python
from backup_delivery_receipt import check_record, summarize

# Example record — every value below is an illustrative placeholder,
# not real backup data.
record = {
    "backup_id": "example-backup-1",
    "generated_at": "2026-01-01T02:00:00Z",
    "size_bytes": 123456,               # example size
    "expected_size_bytes": 123456,      # example size
    "uploaded_at": "2026-01-01T02:10:00Z",
    "upload_receipt_present": True,
    "link_expires_at": "2026-01-03T02:00:00Z",
    "notified_at": "2026-01-01T02:15:00Z",
    "ack_at": "2026-01-01T03:00:00Z",
    "ack_required": True,
    "approval_state": "approved",
}

check_record(record)
# {"backup_id": "example-backup-1", "verdict": "delivered", "reasons": []}

summarize([record, ...])
# {"total": ..., "counts": {verdict: n, ...},
#  "blocking": [{"backup_id": ..., "verdict": ...}, ...],  # non-delivered
#  "truncated": False}  # True if the input iterable raised mid-iteration
```

## Fields

| Field | Type | Meaning |
|---|---|---|
| `backup_id` | str (required) | Identifier echoed back in results |
| `generated_at` | ISO 8601 str or null | When the backup archive was generated |
| `size_bytes` | int or null | Actual archive size |
| `expected_size_bytes` | int or null | Expected size, if known beforehand |
| `uploaded_at` | ISO 8601 str or null | When the upload completed |
| `upload_receipt_present` | bool (default false) | Storage returned an upload receipt |
| `link_expires_at` | ISO 8601 str or null | When the delivery/download link expires |
| `notified_at` | ISO 8601 str or null | When the recipient was notified |
| `ack_at` | ISO 8601 str or null | When the recipient acknowledged receipt |
| `ack_required` | bool (default false) | Whether acknowledgement is part of delivery |
| `approval_state` | `approved` / `pending` / `timeout` / `none` (default `none`) | Human approval gate for the upload |

Timestamps must be `YYYY-MM-DDTHH:MM:SS[.mmm|.ffffff][Z|+HH:MM]`
(ASCII digits, exactly 3 or 6 fractional digits, no surrounding
whitespace);
naive timestamps are read as UTC. Unknown fields are rejected (the
verdict is `insufficient_evidence`; field names are never echoed back).

## Verdicts

| Verdict | Meaning |
|---|---|
| `delivered` | Full chain of evidence, timestamps in order (see below) |
| `generated_not_uploaded` | Archive generated, but no upload evidence |
| `uploaded_not_notified` | Upload evidence present, recipient never notified |
| `link_expired_before_ack` | Acknowledgement arrived at or after link expiry |
| `approval_blocked` | Approval `pending`/`timeout` and the backup was never uploaded — blocked on a human, not a failed job to retry blindly |
| `inconsistent_evidence` | Evidence contradicts itself: inverted timestamp order, size mismatch, notification without upload, ack without notification, `uploaded_at` without an upload receipt, upload despite ungranted approval, link already expired when the notification was sent |
| `insufficient_evidence` | Key evidence missing or malformed: no `generated_at`, missing/empty `backup_id`, `expected_size_bytes` without `size_bytes`, malformed timestamp, wrong types, unknown fields, or `ack_required` with no `ack_at` |

### What counts as `delivered`

Generation + upload receipt (`upload_receipt_present` must be true;
`uploaded_at` is the optional timing of that upload — an
`uploaded_at` with no receipt is `inconsistent_evidence`, while a
receipt without `uploaded_at` still counts as upload evidence) +
notification, with
`generated_at <= uploaded_at <= notified_at <= ack_at` for whichever
timestamps are present, and size matching `expected_size_bytes` when both
are given.

- If `ack_required` is **false**, notification completes delivery; no
  acknowledgement is needed. (A late ack that lands after link expiry is
  still flagged `link_expired_before_ack` — evidence of a broken chain
  is not ignored just because ack was optional.)
- If `ack_required` is **true**, `ack_at` must also be present and
  strictly before `link_expires_at` (when an expiry is known). An ack
  exactly at expiry counts as expired.
- Generation alone is **never** `delivered`, and missing key evidence is
  **never** `delivered`.

## Neighbouring checkers

Same family, different chains — no overlap:

- `mirror-sync-deployment-verifier` — did a mirrored deployment actually
  land on both machines (deployment receipts)?
- `daily-claim-mechanism-auditor` — is a daily-claim mechanism actually
  claiming (mechanism health)?
- `quota-panel-staleness-detector` — is a quota panel frozen/stale?
- **This repo** — did a backup actually get delivered (generation →
  upload → notification → acknowledgement evidence)?

## Non-goals

- Performing backups, uploads, notifications, or approvals.
- Judging whether a link is expired *right now* — there is no clock
  input; expiry is only judged against the recorded ack/notification.
- Verifying archive contents or checksums; `size_bytes` vs
  `expected_size_bytes` is the only integrity signal consumed.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
