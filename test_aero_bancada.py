import json
import tempfile
import unittest
from pathlib import Path

from aero import DRONE
from aero_bancada import process_capture
from scapy.layers.inet import IP, UDP
from scapy.layers.l2 import Ether
from scapy.utils import PcapNgWriter
from simulador_aero import fragments


class BenchTests(unittest.TestCase):
    def test_reads_only_video_from_target_pair_and_audits_other_events(self):
        def packet(src, dst, sport, dport, payload, stamp):
            decoded = (Ether(src="02:00:00:00:00:01", dst="02:00:00:00:00:02") /
                       IP(src=src, dst=dst) / UDP(sport=sport, dport=dport) / payload)
            decoded.time = stamp
            return decoded

        with tempfile.TemporaryDirectory() as root:
            peer = "192.168.4.21"
            pcap = Path(root) / "lab.pcapng"
            output = Path(root) / "audit"
            with PcapNgWriter(str(pcap)) as writer:
                writer.write(packet(peer, DRONE, 12345, 8080, b"Bv", 99))
                writer.write(packet(peer, DRONE, 12346, 8090, b"test", 99))
                writer.write(packet(DRONE, peer, 8090, 12346, b"test", 99))
                writer.write(packet(DRONE, "192.168.4.101", 8080, 12345, b"outside", 99))
                for frame in (1, 2):
                    for frag in fragments(frame, 1):
                        writer.write(packet(DRONE, peer, 8080, 12345, frag, 99 + frame))
            process_capture(pcap, output, peer)
            audit = json.loads((output / "diagnostico.json").read_text())
            self.assertEqual(audit["counts"]["outside_pair"], 1)
            self.assertEqual(audit["client_ip"], peer)
            self.assertEqual(audit["control_or_outbound_video_events"][0]["event"], "video_start_request")
            self.assertEqual(len(audit["control_or_outbound_video_events"]), 3)
            self.assertTrue(audit["review_required"])
            result = json.loads((output / "estabilidade.json").read_text())
            stream, = result["streams"]
            self.assertEqual(stream["resolutions"], {"352x240": 2})
            self.assertEqual(stream["fps"], 1)
            self.assertIsNone(stream["loss"])


if __name__ == "__main__":
    unittest.main()
