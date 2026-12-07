import socket
import struct
import unittest

from aero_android_udp_bridge import AndroidT6VideoSource, DatagramFramer, VideoDatagramGate


class AndroidUdpBridgeTests(unittest.TestCase):
    def test_length_framing_preserves_udp_packet_boundaries(self):
        framer = DatagramFramer()
        self.assertEqual(framer.feed(struct.pack("!H", 3) + b"abc" + struct.pack("!H", 2) + b"xy"),
                         [b"abc", b"xy"])

    def test_length_framing_handles_split_tcp_reads(self):
        framer = DatagramFramer()
        packet = struct.pack("!H", 4) + b"data"
        self.assertEqual(framer.feed(packet[:3]), [])
        self.assertEqual(framer.feed(packet[3:]), [b"data"])

    def test_rejects_oversized_or_empty_packets(self):
        framer = DatagramFramer(max_packet=4)
        with self.assertRaises(ValueError):
            framer.feed(struct.pack("!H", 5))
        with self.assertRaises(ValueError):
            framer.feed(b"\x00\x00")

    def test_only_exact_video_port_and_payloads_are_allowed(self):
        gate = VideoDatagramGate("192.168.4.153")
        self.assertTrue(gate.accept_command(b"Bv"))
        self.assertTrue(gate.accept_command(b"By"))
        self.assertTrue(gate.accept_command(b"Bw"))
        for command in (b"Bx", b"takeoff", b"Bv\x00", b""):
            self.assertFalse(gate.accept_command(command))
        self.assertTrue(gate.accept_source(("192.168.4.153", 8080)))
        self.assertFalse(gate.accept_source(("192.168.4.153", 8090)))
        self.assertFalse(gate.accept_source(("192.168.4.1", 8080)))

    def test_framing_encoder_refuses_invalid_payloads(self):
        self.assertEqual(DatagramFramer.encode(b"Bv"), b"\x00\x02Bv")
        for value in (b"", b"x" * 65508):
            with self.assertRaises(ValueError):
                DatagramFramer.encode(value)

    def test_host_statistics_are_observation_only_and_snapshot_isolated(self):
        source = AndroidT6VideoSource("test-device", "adb")
        snapshot = source.stats()
        self.assertEqual(snapshot["udp_datagrams"], 0)
        snapshot["udp_datagrams"] = 99
        self.assertEqual(source.stats()["udp_datagrams"], 0)


if __name__ == "__main__":
    unittest.main()
