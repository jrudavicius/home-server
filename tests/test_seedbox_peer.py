"""Drive the peer service with a fake clock, Docker endpoint and NAT-PMP gateway."""

from contextlib import redirect_stdout
from dataclasses import replace
import io
from ipaddress import IPv4Address
import re
import struct
import unittest
from unittest.mock import patch

from host.portable import seedbox_peer as peer


def reply(opcode, port=45001, seconds=60, version=0, result=0, internal=0, epoch=99):
    return struct.pack("!BBHIHHI", version, opcode + 128, result, epoch, internal, port, seconds)


class ProtonPeer(unittest.TestCase):
    def setUp(self):
        self.forwarder = peer.Forwarder()
        self.target = peer.Target(8, IPv4Address("10.2.0.2"), 12, IPv4Address("172.29.0.2"), "a"*64, "boot1")
        self.discover = self.enterContext(patch.object(peer, "discover", return_value=self.target))
        self.sync = self.enterContext(patch.object(peer, "sync_client"))
        self.nft = self.enterContext(patch.object(peer, "nft"))
        self.installed = self.enterContext(patch.object(peer, "lease_installed", return_value=True))
        self.enterContext(patch.object(peer, "docker_filter"))
        self.clock = self.enterContext(patch.object(peer.time, "monotonic", return_value=100))
        self.enterContext(patch.object(peer.socket, "SO_BINDTODEVICE", 25, create=True))
        self.sock = self.enterContext(patch.object(peer.socket, "socket")).return_value.__enter__.return_value
        self.log = self.enterContext(redirect_stdout(io.StringIO()))

    def responses(self, *packets):
        self.sock.recv.side_effect = packets
        self.forwarder.reconcile()

    def test_acquire_resync_daemon_and_renew_using_shorter_grant(self):
        self.responses(reply(1), reply(2, seconds=40))
        self.assertEqual(self.forwarder.lease, peer.Lease(45001, 108, 140))
        self.assertEqual([c.args[0] for c in self.sock.send.call_args_list],
                         [struct.pack("!BBHHHI", 0, op, 0, 0, 1, 60) for op in (1, 2)])
        self.sock.bind.assert_called_once_with(("10.2.0.2", 0))
        self.sock.setsockopt.assert_called_once_with(peer.socket.SOL_SOCKET, 25, b"wg-proton\0")
        self.sock.connect.assert_called_once_with(("10.2.0.1", 5351))
        self.sync.assert_called_once_with(self.target, 45001)
        self.clock.return_value = 105
        self.forwarder.reconcile()
        self.assertEqual(self.sync.call_count, 2)
        self.assertEqual(self.sock.send.call_count, 2)
        self.assertEqual(self.nft.call_count, 3)  # close, mark request, publish; the poll did not extend it
        self.assertIn("timeout 38000ms", self.nft.call_args.args[0])
        self.clock.return_value = 108
        self.responses(reply(1), reply(2))
        self.assertEqual(self.forwarder.lease, peer.Lease(45001, 136, 168))

    def test_slow_successful_renewal_keeps_kernel_timeouts_overlapping(self):
        def kernel_expiry():
            timeout = re.search(r"timeout (\d+)ms", self.nft.call_args.args[0])
            return self.clock.return_value + int(timeout.group(1)) / 1000

        for grant, check_time in ((60, 15), (40, 19)):
            with self.subTest(grant=grant, check_time=check_time):
                self.forwarder = peer.Forwarder()
                self.sync.side_effect = None
                self.responses(reply(1), reply(2, seconds=grant))

                def slow_check(*args):
                    self.clock.return_value += check_time

                self.sync.side_effect = slow_check
                # Exercise consecutive renewals, including a poll just before one is due.
                for offset in (0, -1, 0):
                    old_deadline = kernel_expiry()
                    self.clock.return_value = max(self.clock.return_value + 0.1,
                                                  self.forwarder.lease.renew_at + offset)
                    self.nft.reset_mock()
                    self.sync.reset_mock()
                    self.responses(reply(1), reply(2, seconds=grant))
                    self.sync.assert_called_once_with(self.target, 45001)
                    self.assertEqual(self.nft.call_count, 2)  # mark request, then publish
                    latest_commit = self.clock.return_value + self.nft.call_args.kwargs["timeout"]
                    self.assertLess(latest_commit, old_deadline)
                    self.assertGreater(kernel_expiry(), old_deadline)
                    self.assertLessEqual(kernel_expiry() + self.nft.call_args.kwargs["timeout"],
                                         self.forwarder.lease.expires)

    def test_slow_initial_check_refreshes_once_and_verifies_a_changed_port(self):
        def slow_check(*args):
            self.clock.return_value += 19

        self.sync.side_effect = slow_check
        for final_port in (45001, 45002):
            with self.subTest(final_port=final_port):
                self.forwarder = peer.Forwarder()
                self.sync.reset_mock()
                start = self.clock.return_value
                self.responses(reply(1), reply(2, seconds=40),
                               reply(1, final_port), reply(2, final_port, seconds=40))
                ports_checked = [call.args[1] for call in self.sync.call_args_list]
                self.assertEqual(ports_checked, [45001] if final_port == 45001 else [45001, 45002])
                self.assertEqual(self.forwarder.lease.port, final_port)
                self.assertEqual(self.forwarder.lease.expires, start + 19 + 40)
                self.assertIn(f"{final_port} timeout", self.nft.call_args.args[0])

    def test_guard_refresh_on_same_address_requires_fresh_allocation(self):
        self.responses(reply(1), reply(2))
        self.installed.return_value = False
        self.responses(reply(1, port=45002), reply(2, port=45002))
        self.assertEqual(self.forwarder.lease.port, 45002)
        self.sync.assert_called_with(self.target, 45002)

    def test_changed_port_closes_before_sync_and_reopens_only_after_success(self):
        self.responses(reply(1), reply(2))
        self.clock.return_value = 146

        def check_port(_target, port):
            if port == 45002:
                self.assertEqual(self.nft.call_args.args, (peer.policy(),))

        self.sync.side_effect = check_port
        self.responses(reply(1, 45002), reply(2, 45002))
        self.sync.assert_called_with(self.target, 45002)
        self.assertIn("45002 timeout", self.nft.call_args.args[0])
        self.assertNotIn("45001", self.nft.call_args.args[0])

    def test_rejected_malformed_or_partial_renewal_closes_ingress_and_recovers(self):
        for invalid in (b"", reply(1) + b"x", reply(1, result=2), reply(2), reply(1, version=1),
                        reply(1, internal=1), reply(1, port=0), reply(1, port=80), reply(1, port=9091),
                        reply(1, seconds=0), TimeoutError()):
            with self.subTest(invalid=invalid):
                self.responses(reply(1), reply(2))
                self.clock.return_value += 46
                self.responses(invalid)
                self.assertIsNone(self.forwarder.lease)
                self.assertEqual(self.nft.call_args.args, (peer.policy(),))
                self.assertEqual(self.forwarder.status, "renewal failed")
        for second in (reply(2, port=45002), reply(2, epoch=1), reply(2, result=3), TimeoutError()):
            self.responses(reply(1), second)
            self.assertIsNone(self.forwarder.lease)
            self.assertEqual(self.forwarder.status, "allocation failed")

    def test_restart_replacement_and_tunnel_reconnection_reacquire(self):
        for target in (self.target, replace(self.target, started_at="boot2"),
                       replace(self.target, client_ip=IPv4Address("172.29.0.3"), container_id="b"*64),
                       replace(self.target, tunnel_ip=IPv4Address("10.2.0.3"), tunnel_index=13)):
            self.discover.return_value = target
            self.responses(reply(1), reply(2))
            self.sync.assert_called_with(target, 45001)
            self.assertEqual(self.nft.call_args_list[-3].args, (peer.policy(),))
            self.assertEqual(self.forwarder.status, "active")
        self.assertEqual(self.sock.send.call_count, 8)

    def test_endpoint_race_sync_failure_and_expiry_cannot_open_ingress(self):
        self.discover.side_effect = [self.target, replace(self.target, started_at="boot2")]
        self.responses(reply(1), reply(2))
        self.assertEqual(self.nft.call_args.args, (peer.policy(),))
        self.discover.side_effect = None
        self.sync.side_effect = ValueError("private RPC response")
        self.responses(reply(1), reply(2))
        self.assertEqual(self.forwarder.status, "torrent client synchronization failed")
        self.assertNotIn("private RPC response", self.log.getvalue())
        self.assertIsNone(self.forwarder.lease)
        self.sync.side_effect = lambda *_: setattr(self.clock, "return_value", 161)
        self.responses(reply(1), reply(2))
        self.assertIsNone(self.forwarder.lease)
        self.assertEqual(self.nft.call_args.args, (peer.policy(),))
