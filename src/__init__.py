"""backup-delivery-receipt-checker: offline backup delivery evidence audit."""

from .backup_delivery_receipt import VERDICTS, check_record, summarize

__all__ = ["VERDICTS", "check_record", "summarize"]
