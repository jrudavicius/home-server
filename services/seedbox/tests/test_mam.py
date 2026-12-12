"""Contract, persistence and uncertainty cases that complement the real tracker smoke."""

from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mam"))
from authorization import CHECK, MAX_AGE, REPAIRS, Verdict, verdict
from coordinator import Monitor, PHASE_LABELS, log_status, owner_authorization
from daemon import NotSent
from recovery import AMBIGUOUS, FAILED, ISSUED, NATIVE, PENDING, SUCCEEDED, RPC, Recovery, observe, tracker_policy


KEY = "a" * 40
IP = "192.0.2.1"
HOST = "tracker.fixture.test"


def contact(now=1000, status=200, success=True, msg="No change"):
    return {"hasCookie": True, "lastMamContact": {
        "at": datetime.fromtimestamp(now, timezone.utc).isoformat() + "[UTC]", "ip": IP, "reached": True,
        "ipUpdate": {"httpStatus": status, "success": success, "msg": msg}}}


class Authorization(unittest.TestCase):
    def test_rotated_owner_username_is_read_for_each_call(self):
        with tempfile.TemporaryDirectory() as temp, patch("coordinator.RPC_DIR", Path(temp)), \
                patch("coordinator.secret", return_value="fixture"):
            username = Path(temp) / "owner-username"
            username.write_text("owner-one")
            original = owner_authorization()
            username.write_text("owner-two")
            self.assertNotEqual(owner_authorization(), original)
            username.unlink()
            with self.assertRaises(FileNotFoundError):
                owner_authorization()

    def test_api_contract(self):
        for msg in ("Completed", "No change"):
            self.assertTrue(verdict(contact(msg=msg), 1000).accepted)
        for msg, guidance in REPAIRS.items():
            with self.subTest(msg=msg):
                v = verdict(contact(status=403, success=False, msg=msg.title()), 1000)
                self.assertEqual((v.title, v.action), ("Authorization rejected", guidance))
        self.assertIn("hourly", verdict(contact(status=429, success=False, msg="Last change too recent"), 1000).action)
        for status, success, msg in ((200, False, "Completed"), (429, True, "Completed"),
                                     (200, 1, "Completed"), (200, True, "Invalid Session"),
                                     (500, False, "passkey"), (200, True, {})):
            v = verdict(contact(status=status, success=success, msg=msg), 1000)
            self.assertEqual((v.title, v.action), ("Authorization unconfirmed", CHECK))
            self.assertNotIn("passkey", repr(v))

    def test_redacted_repair_action_triggers_log_change(self):
        monitor = Mock(progress="waiting", counts={})
        statuses = []
        for message in ("Invalid Session - ASN Mismatch", "Invalid Session", "private-raw-response"):
            monitor.current.return_value = verdict(contact(status=403, success=False, msg=message), 1000)
            statuses.append(log_status(monitor))
        self.assertIn(REPAIRS["invalid session - asn mismatch"], statuses[0])
        self.assertIn(REPAIRS["invalid session"], statuses[1])
        self.assertNotEqual(statuses[0], statuses[1])
        self.assertNotIn("private-raw-response", str(statuses))
        self.assertNotIn(IP, str(statuses))
        self.assertEqual(log_status(monitor), statuses[2])

    def test_staleness_transport_and_malformed_input(self):
        self.assertTrue(verdict(contact(), 1000 + MAX_AGE).accepted)
        self.assertFalse(verdict(contact(), 1001 + MAX_AGE).accepted)
        for field in ("at", "ip", "ipUpdate", "reached"):
            v = contact()
            v["lastMamContact"][field] = None
            self.assertFalse(verdict(v, 1000).accepted)
        for kind in ("timeout-error", "network-error", "json-parse-error"):
            state = contact()
            state["lastMamContact"].update(reached=False, error={"type": kind, "message": "secret-cookie"})
            v = verdict(state, 1000)
            self.assertFalse(v.accepted)
            self.assertNotIn("secret-cookie", repr(v))
        for state in (None, [], {}, {"lastMamContact": None}, contact(1001)):
            self.assertFalse(verdict(state, 1000).accepted)


def torrent():
    tracker = {"announce": "https://" + HOST + "/private-fixture/announce", "tier": 0, "id": 1}
    return {"status": 4, "hash_string": KEY, "metadata_percent_complete": 1, "trackers": [tracker],
            "tracker_stats": [{**tracker, "has_announced": True, "is_backup": False,
                               "last_announce_time": 990, "last_announce_result": "fixture result", "last_announce_succeeded": False,
                               "last_announce_timed_out": True, "last_announce_start_time": 0,
                               "next_announce_time": 1400, "announce_state": 1}]}


class Daemon:
    generation = "fixture-daemon"

    def __init__(self):
        self.rows = [torrent()]
        self.calls = []
        self.behavior = "sent"
        self.hooks_disabled = True

    def guarded(self):
        return nullcontext()

    def exclusive(self):
        return self.hooks_disabled

    def torrents(self, key=None):
        return deepcopy([t for t in self.rows if key is None or t["hash_string"] == key])

    def call(self, method, params):
        if method != "torrent_reannounce" or params != {"ids": [KEY]}:
            raise AssertionError((method, params))
        self.calls.append(params)
        if self.behavior == "unavailable":
            raise NotSent
        if self.behavior == "lost":
            raise ConnectionError
        if self.behavior == "sent":
            self.rows[0]["tracker_stats"][0].update(announce_state=2, next_announce_time=0)
        return {}


class Reconciliation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.policy = self.path / "policy"
        self.policy.write_text(json.dumps({"tracker_hosts": [HOST], "exclusive_rpc": True}))
        self.now, self.result = 1000, Verdict()
        self.rpc = Daemon()
        self.start()

    def start(self):
        self.worker = Recovery(self.path / "db", self.rpc, lambda: self.result, self.policy, lambda: self.now)
        self.addCleanup(self.worker.db.close)

    def accepted(self, ip=IP):
        self.now += 1
        self.result = Verdict("Authorization accepted", "Observe", self.now, ip)
        return self.worker.poll()

    @property
    def stats(self):
        return self.rpc.rows[0]["tracker_stats"][0]

    def test_legacy_pending_row_survives_migration_and_display_copy_changes(self):
        self.rpc.behavior = "deferred"
        self.accepted()
        with self.worker.db:
            self.worker.db.execute("UPDATE torrent SET phase='Waiting for permitted reannounce'")
            self.worker.db.execute("PRAGMA user_version=0")
        with patch.dict(PHASE_LABELS, {PENDING: "Retry scheduled"}):
            self.start()
            self.assertEqual(self.worker.summary(), {"pending": 1})
            monitor = Monitor("fixture")
            monitor.counts = self.worker.summary()
            self.assertIn(b"Retry scheduled (1)", monitor.page())
            self.accepted()
            self.assertEqual(len(self.rpc.calls), 1)
            self.now += 30
            self.rpc.behavior = "sent"
            self.accepted()
            self.assertEqual(len(self.rpc.calls), 2)
        self.start()
        self.assertEqual(self.worker.summary(), {"issued": 1})
        self.assertEqual(self.worker.db.execute("PRAGMA user_version").fetchone()[0], 1)

    def test_deferred_gate_restart_and_single_subsequent_success(self):
        self.rpc.behavior = "deferred"
        self.accepted()
        self.assertEqual(self.worker.summary(), {PENDING: 1})
        self.start()
        self.worker.poll()  # No new accepted contact.
        self.accepted()
        self.assertEqual(len(self.rpc.calls), 1)
        self.now += 30
        self.rpc.behavior = "sent"
        self.accepted()
        self.assertEqual(self.worker.summary(), {ISSUED: 1})
        self.stats.update(last_announce_time=self.now + 1, last_announce_start_time=self.now,
                          last_announce_succeeded=True, last_announce_timed_out=False)
        self.accepted()
        self.assertEqual(self.worker.summary(), {SUCCEEDED: 1})
        self.start()
        self.accepted()
        self.assertEqual(len(self.rpc.calls), 2)  # One proven native no-op, one issued.

    def test_positive_non_delivery_keeps_bounded_pending_work(self):
        self.rpc.behavior = "unavailable"
        self.accepted()
        self.assertEqual(self.worker.summary(), {PENDING: 1})
        self.start()
        self.accepted()
        self.assertEqual(len(self.rpc.calls), 1)
        self.now += 30
        self.rpc.behavior = "sent"
        self.accepted()
        self.assertEqual(self.worker.summary(), {ISSUED: 1})

    def test_lost_reply_is_not_replayed_and_a_new_failure_is_visible(self):
        self.rpc.behavior = "lost"
        with self.assertRaises(ConnectionError):
            self.accepted()
        self.start()
        self.accepted()
        self.accepted()
        self.stats.update(last_announce_time=self.now + 1)
        self.accepted()
        self.assertEqual(self.worker.summary(), {FAILED: 1})
        self.assertEqual(len(self.rpc.calls), 1)

    def test_same_exit_gap_with_success_failure_and_unknown_ordering(self):
        for result in ("same", "ok", "failure", "lost", "regressed", "daemon"):
            with self.subTest(result=result), tempfile.TemporaryDirectory() as temp:
                self.path = Path(temp)
                self.rpc = Daemon()
                self.stats.update(last_announce_succeeded=True, last_announce_timed_out=False)
                self.start()
                self.accepted()
                self.start()
                if result != "same":
                    self.stats.update(last_announce_time=self.now + 1, last_announce_succeeded=result == "ok",
                                      last_announce_timed_out=result != "ok")
                if result == "lost":
                    self.stats["has_announced"] = False
                if result == "regressed":
                    self.stats["last_announce_time"] = 600
                if result == "daemon":
                    self.rpc.generation = "restarted"
                self.worker.poll()
                self.assertEqual(self.rpc.calls, [])
                self.accepted()
                self.start()
                self.accepted()
                self.assertEqual(len(self.rpc.calls), int(result == "failure"))

    def test_rejection_exit_changes_removal_and_ambiguous_delay(self):
        self.stats.update(last_announce_timed_out=False, last_announce_result="Tracker did not respond")
        self.accepted()
        self.assertEqual(self.worker.summary(), {NATIVE: 1})
        self.stats.update(last_announce_timed_out=True, last_announce_time=self.now)
        self.result = Verdict(at=self.now)
        self.worker.poll()
        self.assertEqual(self.rpc.calls, [])
        self.rpc.behavior = "deferred"
        self.accepted("192.0.2.2")
        self.assertEqual(self.worker.summary(), {PENDING: 1})
        self.result = Verdict("Authorization stale", at=self.now)
        self.worker.poll()
        self.now += 40
        self.worker.poll()
        self.rpc.rows.clear()
        self.accepted("192.0.2.3")
        self.assertEqual(self.worker.summary(), {})
        self.assertEqual(len(self.rpc.calls), 1)

    def test_final_read_revalidates_eligibility_and_authorization(self):
        for change in ("pause", "replace", "removed", "hooks", "contact"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                self.path = Path(temp)
                self.rpc = Daemon()
                self.start()
                def change_after_selection():
                    if change == "pause":
                        self.rpc.rows[0]["status"] = 0
                    elif change == "replace":
                        self.rpc.rows[0]["trackers"][0]["announce"] = "https://other.test/announce"
                    elif change == "removed":
                        self.rpc.rows.clear()
                    elif change == "contact":
                        self.result = Verdict(at=self.now)
                    return change != "hooks"
                self.rpc.exclusive = change_after_selection
                self.accepted()
                self.assertEqual(self.rpc.calls, [])

    def test_only_complete_matching_tracker_lists_and_running_torrents(self):
        for status in range(7):
            row = torrent()
            row["status"] = status
            self.assertEqual(bool(observe(row, {HOST})), status in (4, 6))
        for url in ("http://unknown.test", f"http://{HOST}.extra.test/x", f"http://{HOST}@other.test",
                    f"http://user@{HOST}/x", f"http://{HOST}:bad/x", f"file://{HOST}/x"):
            row = torrent()
            row["trackers"][0]["announce"] = row["tracker_stats"][0]["announce"] = url
            self.assertIsNone(observe(row, {HOST}))
        for field in ("trackers", "tracker_stats", "hash_string", "metadata_percent_complete"):
            row = torrent()
            row.pop(field)
            self.assertIsNone(observe(row, {HOST}))
        row = torrent()
        backup = {"id": 2, "tier": 0, "announce": f"http://{HOST}/backup"}
        row["trackers"].append(backup)
        row["tracker_stats"].append({**backup, "is_backup": True})
        self.assertIsNotNone(observe(row, {HOST}))
        row["trackers"][1]["tier"] = row["tracker_stats"][1]["tier"] = 1
        self.assertIsNone(observe(row, {HOST}))

    def test_in_flight_start_does_not_verify_an_older_success(self):
        self.stats.update(last_announce_succeeded=True, last_announce_timed_out=False,
                          announce_state=3, last_announce_start_time=1001)
        self.accepted()
        self.assertEqual(self.worker.summary(), {NATIVE: 1})
        self.assertIsNone(self.worker.latest_result())

    def test_conflicting_results_in_the_same_second_stay_native(self):
        self.stats.update(last_announce_timed_out=False)
        self.accepted()
        original = self.worker.db.execute("SELECT result FROM torrent").fetchone()[0]
        self.stats.update(last_announce_result="different failure", last_announce_timed_out=True)
        self.accepted("192.0.2.2")
        self.start()
        self.accepted("192.0.2.3")
        self.assertEqual(self.rpc.calls, [])
        self.assertEqual(self.worker.summary(), {AMBIGUOUS: 1})
        self.assertEqual(self.worker.db.execute("SELECT result FROM torrent").fetchone()[0], original)
        self.stats.update(last_announce_time=1003)
        self.accepted("192.0.2.4")
        self.assertEqual(len(self.rpc.calls), 1)

    def test_return_to_original_result_cannot_clear_a_conflict(self):
        self.rpc.hooks_disabled = False
        self.accepted()
        self.stats["last_announce_result"] = "contradiction"
        self.accepted()
        self.stats["last_announce_result"] = "fixture result"
        self.rpc.hooks_disabled = True
        self.accepted("192.0.2.2")
        self.assertEqual(self.worker.summary(), {AMBIGUOUS: 1})
        self.assertEqual(self.rpc.calls, [])

    def test_tracker_retry_during_final_authorization_read_stays_native(self):
        self.stats["next_announce_time"] = 1002

        def read():
            if self.worker.summary().get(PENDING):
                self.now = 1003
                self.stats.update(last_announce_time=1003, last_announce_result="tracker wait",
                                  last_announce_timed_out=False, next_announce_time=1603)
            return self.result

        self.worker.read_contact = read
        self.accepted()
        self.assertEqual(self.rpc.calls, [])
        self.assertEqual(self.worker.summary(), {NATIVE: 1})

    def test_deadline_crossed_during_write_ahead_stays_native(self):
        self.stats["next_announce_time"] = 1002
        self.worker.clock = lambda: 1002 if self.worker.summary().get(ISSUED) else self.now
        self.accepted()
        self.assertEqual(self.rpc.calls, [])
        self.assertEqual(self.worker.summary(), {NATIVE: 1})

    def rotate_token(self):
        # Exercise the real 409 handshake while a single daemon stays alive.
        rpc = RPC(lambda: "fixture")
        rpc.headers["X-Transmission-Session-Id"] = "previous"
        challenge, success = Mock(status=409), Mock(status=200)
        challenge.getheader.return_value = "rotated"
        success.read.return_value = b'{"id": 1, "result": {}}'
        with patch("recovery.RPC_DIR", self.path), patch("recovery.DaemonConnection") as connection:
            (self.path / "daemon-id").write_text(self.rpc.generation)
            connection.return_value.getresponse.side_effect = [challenge, success]
            rpc.call("session_get", {})
            self.assertEqual(rpc.headers["X-Transmission-Session-Id"], "rotated")
            self.rpc.generation = rpc.generation

    def test_token_rotation_preserves_pending_work(self):
        self.rpc.generation = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        self.rpc.behavior = "deferred"
        self.accepted()
        self.rotate_token()
        self.now += 31
        self.rpc.behavior = "sent"
        self.accepted()
        self.assertEqual(self.worker.summary(), {ISSUED: 1})
        self.assertEqual(len(self.rpc.calls), 2)

    def test_token_rotation_does_not_replay_an_uncertain_attempt(self):
        self.rpc.generation = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        self.rpc.behavior = "lost"
        with self.assertRaises(ConnectionError):
            self.accepted()
        self.rotate_token()
        self.accepted()
        self.accepted("192.0.2.2")
        self.assertEqual(len(self.rpc.calls), 1)

    def test_restart_during_inventory_does_not_commit_a_mixed_snapshot(self):
        original = self.rpc.torrents

        def restart():
            self.rpc.generation = "new-daemon"
            return original()

        self.rpc.torrents = restart
        with self.assertRaises(OSError):
            self.accepted()
        self.assertEqual(self.worker.summary(), {})
        self.assertEqual(self.rpc.calls, [])

    def test_final_rejection_is_persisted_before_same_exit_repair(self):
        # The second torrent is healthy during selection, then times out
        # while authorization is rejected between two ordinary polls.
        first = torrent()
        first["hash_string"] = "0" * 40
        self.rpc.rows.append(first)
        self.stats.update(last_announce_succeeded=True, last_announce_timed_out=False)
        contacts = iter([Verdict("Authorization accepted", "Observe", 1001, IP),
                         Verdict("Authorization rejected", at=1002)])
        self.now = 1002
        self.worker.read_contact = lambda: next(contacts)
        self.worker.poll()
        self.assertFalse(self.worker.auth()["accepted"])
        self.assertEqual(self.worker.auth()["contact"], 1002)
        self.assertEqual(self.worker.summary(), {NATIVE: 2})
        self.assertEqual(self.rpc.calls, [])
        first["status"] = 0
        self.stats.update(last_announce_succeeded=False, last_announce_timed_out=True, last_announce_time=1002)
        self.worker.read_contact = lambda: self.result
        self.accepted()
        self.assertEqual(self.rpc.calls, [{"ids": [KEY]}])

    def test_final_rejection_stops_the_remaining_batch(self):
        other = torrent()
        other["hash_string"] = "b" * 40
        self.rpc.rows.append(other)
        contacts = iter([Verdict("Authorization accepted", "Observe", 1001, IP),
                         Verdict("Authorization rejected", at=1002)])
        self.worker.read_contact = lambda: next(contacts)
        self.now = 1002
        self.worker.poll()
        self.assertEqual(self.worker.summary(), {NATIVE: 2})
        self.assertEqual(self.rpc.calls, [])

    def test_first_completed_timeout_during_downtime_is_reconciled_once(self):
        self.stats.update(has_announced=False, last_announce_time=0)
        self.accepted()
        self.assertEqual(self.rpc.calls, [])
        self.now += 10
        self.stats.update(has_announced=True, last_announce_time=self.now)
        self.start()
        self.worker.poll()  # Still waiting for fresh authorization.
        self.assertEqual(self.rpc.calls, [])
        self.accepted()
        self.start()
        self.accepted()
        self.assertEqual(self.rpc.calls, [{"ids": [KEY]}])

    def test_first_completion_must_be_ordered_and_after_last_inventory(self):
        self.stats.update(has_announced=False, last_announce_time=0)
        self.accepted()
        self.now += 10
        self.accepted()
        self.stats.update(has_announced=True, last_announce_time=self.now)
        self.start()
        self.accepted()
        self.accepted("192.0.2.2")
        self.assertEqual(self.rpc.calls, [])
        self.assertEqual(self.worker.summary(), {AMBIGUOUS: 1})

    def test_lost_result_cannot_create_a_new_first_announce_baseline(self):
        self.rpc.hooks_disabled = False
        self.accepted()
        self.stats["has_announced"] = False
        self.accepted()
        self.rpc.hooks_disabled = True
        self.stats["has_announced"] = True
        self.start()
        self.accepted("192.0.2.2")
        self.assertEqual(self.rpc.calls, [])

    def test_new_completion_during_authorization_second_resolves_issued_request(self):
        self.now = 1000.4
        self.accepted()
        self.assertEqual(self.worker.summary(), {ISSUED: 1})
        self.stats.update(last_announce_time=1001, last_announce_start_time=1001,
                          last_announce_succeeded=True, last_announce_timed_out=False,
                          announce_state=1, next_announce_time=1601)
        self.start()
        self.accepted()
        self.assertEqual(self.worker.summary(), {SUCCEEDED: 1})
        self.assertEqual(len(self.rpc.calls), 1)

    def test_same_second_without_dispatch_is_not_proof_of_recovery(self):
        self.now = 1000.4
        self.stats.update(last_announce_time=1001, last_announce_start_time=1001,
                          last_announce_succeeded=True, last_announce_timed_out=False)
        self.accepted()
        self.assertIsNone(self.worker.latest_result())

    def test_issue_from_an_older_exit_cannot_confirm_the_new_exit(self):
        self.now = 1000.4
        self.accepted()
        self.stats.update(last_announce_time=1002, last_announce_start_time=1002,
                          last_announce_succeeded=True, last_announce_timed_out=False,
                          announce_state=1, next_announce_time=1602)
        self.accepted("192.0.2.2")
        self.assertIsNone(self.worker.latest_result())

    def test_policy_and_empty_selection_fail_closed(self):
        for hosts in ([], ["*.fixture.test"], ["tracker.fixture.test/announce"], ["example..net"]):
            self.policy.write_text(json.dumps({"tracker_hosts": hosts}))
            with self.assertRaises(ValueError):
                tracker_policy(self.policy)
        for ids in ({}, {"ids": []}, {"ids": ["recently-active"]}):
            with self.assertRaises(ValueError):
                RPC(lambda: "test").call("torrent_reannounce", ids)
