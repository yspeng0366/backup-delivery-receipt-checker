import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from backup_delivery_receipt import check_record, summarize


def full(**overrides):
    record = {
        "backup_id": "example-backup-1",
        "generated_at": "2026-01-01T02:00:00Z",
        "size_bytes": 123456,
        "expected_size_bytes": 123456,
        "uploaded_at": "2026-01-01T02:10:00Z",
        "upload_receipt_present": True,
        "link_expires_at": "2026-01-03T02:00:00Z",
        "notified_at": "2026-01-01T02:15:00Z",
        "ack_at": "2026-01-01T03:00:00Z",
        "ack_required": True,
        "approval_state": "approved",
    }
    record.update(overrides)
    return record


class TestDelivered(unittest.TestCase):
    def test_full_chain_delivered(self):
        self.assertEqual(check_record(full())["verdict"], "delivered")

    def test_ack_not_required_notification_is_delivery(self):
        r = full(ack_required=False, ack_at=None)
        self.assertEqual(check_record(r)["verdict"], "delivered")

    def test_receipt_without_uploaded_at_still_counts(self):
        r = full(uploaded_at=None)
        self.assertEqual(check_record(r)["verdict"], "delivered")

    def test_no_link_expiry_known(self):
        self.assertEqual(check_record(full(link_expires_at=None))["verdict"], "delivered")

    def test_no_sizes_at_all(self):
        r = full(size_bytes=None, expected_size_bytes=None)
        self.assertEqual(check_record(r)["verdict"], "delivered")

    def test_naive_timestamps_read_as_utc(self):
        r = full(generated_at="2026-01-01T02:00:00", uploaded_at="2026-01-01T02:10:00")
        self.assertEqual(check_record(r)["verdict"], "delivered")

    def test_timezone_offsets_compared_correctly(self):
        # 10:10 at +08:00 is 02:10 UTC, after generation at 02:00 UTC.
        r = full(uploaded_at="2026-01-01T10:10:00+08:00")
        self.assertEqual(check_record(r)["verdict"], "delivered")

    def test_equal_timestamps_allowed(self):
        r = full(uploaded_at="2026-01-01T02:00:00Z", notified_at="2026-01-01T02:00:00Z")
        self.assertEqual(check_record(r)["verdict"], "delivered")


class TestChainGaps(unittest.TestCase):
    def test_generated_only_never_delivered(self):
        r = {"backup_id": "b", "generated_at": "2026-01-01T02:00:00Z"}
        self.assertEqual(check_record(r)["verdict"], "generated_not_uploaded")

    def test_generated_with_size_still_not_uploaded(self):
        r = full(uploaded_at=None, upload_receipt_present=False,
                 notified_at=None, ack_at=None)
        self.assertEqual(check_record(r)["verdict"], "generated_not_uploaded")

    def test_uploaded_not_notified(self):
        r = full(notified_at=None, ack_at=None)
        self.assertEqual(check_record(r)["verdict"], "uploaded_not_notified")

    def test_receipt_only_not_notified(self):
        r = full(uploaded_at=None, notified_at=None, ack_at=None)
        self.assertEqual(check_record(r)["verdict"], "uploaded_not_notified")

    def test_ack_required_but_missing(self):
        r = full(ack_at=None)
        self.assertEqual(check_record(r)["verdict"], "insufficient_evidence")

    def test_link_expired_before_ack(self):
        r = full(ack_at="2026-01-04T00:00:00Z")
        self.assertEqual(check_record(r)["verdict"], "link_expired_before_ack")

    def test_ack_exactly_at_expiry_is_expired(self):
        r = full(ack_at="2026-01-03T02:00:00Z")
        self.assertEqual(check_record(r)["verdict"], "link_expired_before_ack")

    def test_late_ack_flagged_even_when_ack_optional(self):
        r = full(ack_required=False, ack_at="2026-01-04T00:00:00Z")
        self.assertEqual(check_record(r)["verdict"], "link_expired_before_ack")


class TestApproval(unittest.TestCase):
    def test_pending_not_uploaded_is_blocked(self):
        r = full(uploaded_at=None, upload_receipt_present=False,
                 notified_at=None, ack_at=None, approval_state="pending")
        self.assertEqual(check_record(r)["verdict"], "approval_blocked")

    def test_timeout_not_uploaded_is_blocked(self):
        r = full(uploaded_at=None, upload_receipt_present=False,
                 notified_at=None, ack_at=None, approval_state="timeout")
        self.assertEqual(check_record(r)["verdict"], "approval_blocked")

    def test_pending_but_uploaded_is_inconsistent(self):
        r = full(approval_state="pending")
        self.assertEqual(check_record(r)["verdict"], "inconsistent_evidence")

    def test_approval_none_full_chain_delivered(self):
        self.assertEqual(check_record(full(approval_state="none"))["verdict"], "delivered")


class TestInconsistent(unittest.TestCase):
    def test_size_mismatch(self):
        self.assertEqual(check_record(full(size_bytes=999))["verdict"],
                         "inconsistent_evidence")

    def test_uploaded_without_receipt(self):
        r = full(upload_receipt_present=False)
        self.assertEqual(check_record(r)["verdict"], "inconsistent_evidence")

    def test_notified_without_upload(self):
        r = full(uploaded_at=None, upload_receipt_present=False, ack_at=None)
        self.assertEqual(check_record(r)["verdict"], "inconsistent_evidence")

    def test_ack_without_notification(self):
        r = full(notified_at=None)
        self.assertEqual(check_record(r)["verdict"], "inconsistent_evidence")

    def test_upload_before_generation(self):
        r = full(uploaded_at="2026-01-01T01:00:00Z")
        self.assertEqual(check_record(r)["verdict"], "inconsistent_evidence")

    def test_notify_before_upload(self):
        r = full(notified_at="2026-01-01T02:05:00Z")
        self.assertEqual(check_record(r)["verdict"], "inconsistent_evidence")

    def test_ack_before_notify(self):
        r = full(ack_at="2026-01-01T02:12:00Z")
        self.assertEqual(check_record(r)["verdict"], "inconsistent_evidence")

    def test_link_expired_before_notification(self):
        r = full(link_expires_at="2026-01-01T02:14:00Z", ack_at=None,
                 ack_required=False)
        self.assertEqual(check_record(r)["verdict"], "inconsistent_evidence")


class TestInsufficientAndValidation(unittest.TestCase):
    def test_missing_generated(self):
        self.assertEqual(check_record(full(generated_at=None))["verdict"],
                         "insufficient_evidence")

    def test_missing_backup_id(self):
        r = full()
        del r["backup_id"]
        out = check_record(r)
        self.assertEqual(out["verdict"], "insufficient_evidence")
        self.assertIsNone(out["backup_id"])

    def test_non_dict_record(self):
        for bad in (None, 42, "x", [1, 2], {1, 2}):
            self.assertEqual(check_record(bad)["verdict"], "insufficient_evidence")

    def test_unknown_field_rejected_without_echo(self):
        r = full()
        r["mystery_extra_field"] = "value"
        out = check_record(r)
        self.assertEqual(out["verdict"], "insufficient_evidence")
        self.assertNotIn("mystery_extra_field", " ".join(out["reasons"]))

    def test_non_string_key_rejected(self):
        r = full()
        r[("tuple", "key")] = 1
        self.assertEqual(check_record(r)["verdict"], "insufficient_evidence")

    def test_bool_is_not_a_size(self):
        self.assertEqual(check_record(full(size_bytes=True))["verdict"],
                         "insufficient_evidence")

    def test_negative_size(self):
        self.assertEqual(check_record(full(size_bytes=-1))["verdict"],
                         "insufficient_evidence")

    def test_float_size(self):
        self.assertEqual(check_record(full(size_bytes=1.5))["verdict"],
                         "insufficient_evidence")

    def test_huge_size_no_overflow(self):
        big = 10 ** 40
        r = full(size_bytes=big, expected_size_bytes=big)
        self.assertEqual(check_record(r)["verdict"], "delivered")

    def test_expected_without_size(self):
        self.assertEqual(check_record(full(size_bytes=None))["verdict"],
                         "insufficient_evidence")

    def test_malformed_timestamp(self):
        self.assertEqual(check_record(full(uploaded_at="not-a-time"))["verdict"],
                         "insufficient_evidence")

    def test_timestamp_wrong_type(self):
        self.assertEqual(check_record(full(uploaded_at=123456))["verdict"],
                         "insufficient_evidence")

    def test_unhashable_approval_state(self):
        self.assertEqual(check_record(full(approval_state=["pending"]))["verdict"],
                         "insufficient_evidence")

    def test_unknown_approval_state(self):
        self.assertEqual(check_record(full(approval_state="maybe"))["verdict"],
                         "insufficient_evidence")

    def test_receipt_wrong_type(self):
        self.assertEqual(check_record(full(upload_receipt_present="yes"))["verdict"],
                         "insufficient_evidence")

    def test_ack_required_wrong_type(self):
        self.assertEqual(check_record(full(ack_required=1))["verdict"],
                         "insufficient_evidence")


class TestSummarize(unittest.TestCase):
    def test_counts_and_blocking(self):
        records = [
            full(),
            full(backup_id="b2", uploaded_at=None, upload_receipt_present=False,
                 notified_at=None, ack_at=None),
            full(backup_id="b3", notified_at=None, ack_at=None),
        ]
        out = summarize(records)
        self.assertEqual(out["total"], 3)
        self.assertEqual(out["counts"]["delivered"], 1)
        self.assertEqual(out["counts"]["generated_not_uploaded"], 1)
        self.assertEqual(out["counts"]["uploaded_not_notified"], 1)
        self.assertEqual([b["backup_id"] for b in out["blocking"]], ["b2", "b3"])

    def test_all_verdict_keys_present(self):
        out = summarize([])
        self.assertEqual(out["total"], 0)
        self.assertEqual(len(out["counts"]), 7)
        self.assertTrue(all(v == 0 for v in out["counts"].values()))

    def test_dirty_batch_does_not_crash(self):
        out = summarize([None, 42, "junk", full()])
        self.assertEqual(out["total"], 4)
        self.assertEqual(out["counts"]["insufficient_evidence"], 3)
        self.assertEqual(out["counts"]["delivered"], 1)

    def test_dirty_container_does_not_crash(self):
        for bad in (None, 42, "records", {"a": 1}):
            out = summarize(bad)
            self.assertEqual(out["total"], 0)
            self.assertEqual(out["blocking"], [])

    def test_generator_input(self):
        out = summarize(iter([full(), full(backup_id="b2", ack_at=None)]))
        self.assertEqual(out["total"], 2)
        self.assertEqual(out["counts"]["insufficient_evidence"], 1)



class TestReviewRegressions(unittest.TestCase):
    def test_uploaded_at_without_receipt_locked(self):
        r = full(upload_receipt_present=False)
        self.assertEqual(check_record(r)["verdict"], "inconsistent_evidence")

    def test_link_expiry_equal_notification(self):
        r = full(link_expires_at="2026-01-01T02:15:00Z", ack_at=None,
                 ack_required=False)
        self.assertEqual(check_record(r)["verdict"], "inconsistent_evidence")

    def test_pending_notified_without_upload_is_inconsistent(self):
        r = full(uploaded_at=None, upload_receipt_present=False, ack_at=None,
                 approval_state="pending")
        self.assertEqual(check_record(r)["verdict"], "inconsistent_evidence")

    def test_int_key_rejected_without_echo(self):
        r = full()
        r[1] = "x"
        out = check_record(r)
        self.assertEqual(out["verdict"], "insufficient_evidence")
        self.assertNotIn("1", " ".join(out["reasons"]))

    def test_mixed_naive_and_aware_order(self):
        # notified 02:15 naive (=UTC); ack 11:00+08:00 = 03:00 UTC: in order.
        r = full(notified_at="2026-01-01T02:15:00",
                 ack_at="2026-01-01T11:00:00+08:00")
        self.assertEqual(check_record(r)["verdict"], "delivered")

    def test_date_only_timestamp_rejected(self):
        self.assertEqual(check_record(full(generated_at="2026-01-01"))["verdict"],
                         "insufficient_evidence")

    def test_summarize_raising_generator_truncates(self):
        def gen():
            yield full()
            raise RuntimeError("boom")
        out = summarize(gen())
        self.assertEqual(out["total"], 1)
        self.assertTrue(out["truncated"])
        self.assertEqual(out["counts"]["delivered"], 1)

    def test_summarize_not_truncated_normally(self):
        self.assertFalse(summarize([full()])["truncated"])

    def test_blocking_order_and_none_id(self):
        bad = full(backup_id="b9", notified_at=None, ack_at=None)
        out = summarize([None, bad])
        self.assertEqual([b["backup_id"] for b in out["blocking"]], [None, "b9"])

    def test_single_fraction_digit_rejected(self):
        r = full(generated_at="2026-01-01T02:00:00.5Z")
        self.assertEqual(check_record(r)["verdict"], "insufficient_evidence")

    def test_millisecond_fraction_accepted(self):
        r = full(generated_at="2026-01-01T02:00:00.123Z")
        self.assertEqual(check_record(r)["verdict"], "delivered")

    def test_unicode_digits_rejected(self):
        r = full(generated_at="٢٠٢٦-01-01T02:00:00Z")
        self.assertEqual(check_record(r)["verdict"], "insufficient_evidence")

    def test_surrounding_whitespace_rejected(self):
        r = full(generated_at=" 2026-01-01T02:00:00Z ")
        self.assertEqual(check_record(r)["verdict"], "insufficient_evidence")

    def test_module_docstring_documents_truncated(self):
        import backup_delivery_receipt as mod
        self.assertIn("truncated", mod.__doc__)


if __name__ == "__main__":
    unittest.main()
