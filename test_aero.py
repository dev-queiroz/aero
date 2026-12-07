import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image

from aero import DRONE, Frames, analyze, captured, datagram, wificam_event
from scapy.layers.inet import IP, UDP
from scapy.layers.l2 import Ether
from scapy.utils import PcapNgWriter


class AeroTests(unittest.TestCase):
    def test_wificam_events_require_direction_port_and_exact_payload(self):
        outgoing = ("UDP", "192.168.4.21", 42000, DRONE, 8080)
        incoming = ("UDP", DRONE, 8080, "192.168.4.21", 42000)
        self.assertEqual(wificam_event(outgoing, b"Bv"), "video_start_request")
        self.assertEqual(wificam_event(outgoing, b"Bw"), "video_stop_request")
        self.assertEqual(wificam_event(outgoing, b"By"), "camera_switch_request")
        self.assertEqual(wificam_event(incoming, bytes.fromhex("5500010000000199")), "camera_profile_1")
        self.assertEqual(wificam_event(incoming, bytes.fromhex("5500020000000299")), "camera_profile_2")
        self.assertIsNone(wificam_event(incoming, b"Bv"))
        self.assertIsNone(wificam_event(outgoing, b"Bv\x00"))
        self.assertIsNone(wificam_event(outgoing[:-1] + (8090,), b"Bv"))

    def test_wificam_capture_preserves_video_and_records_timeline(self):
        output = BytesIO()
        Image.new("RGB", (32, 24), "blue").save(output, "JPEG")
        with tempfile.TemporaryDirectory() as folder:
            report_path = Path(folder) / "analysis"
            analyze([
                (1000.0, ("UDP", "192.168.4.21", 42000, DRONE, 8080), b"Bv"),
                (1000.1, ("UDP", DRONE, 8080, "192.168.4.21", 42000),
                 bytes.fromhex("5500010000000199")),
                (1000.2, ("UDP", DRONE, 8080, "192.168.4.21", 42000),
                 bytes.fromhex("0100000300000000") + output.getvalue()),
            ], report_path, [8])
            report = json.loads((report_path / "resumo.json").read_text())
            self.assertEqual(report["wificam_events"], {"video_start_request": 1, "camera_profile_1": 1})
            self.assertEqual(len((report_path / "wificam_eventos.csv").read_text().splitlines()), 3)
            self.assertEqual(next(iter(report["wificam_udp8080"].values()))["byte3_values"], {"3": 1})
            self.assertEqual(next(iter(report["jpeg_candidates"].values()))["frames"], 1)

    def test_fragmented_jpeg_and_resync(self):
        output = BytesIO()
        Image.new("RGB", (32, 24), "blue").save(output, "JPEG")
        jpeg = output.getvalue()
        stream = Frames(8)
        self.assertEqual(list(stream.push(b"header00" + jpeg[:200])), [])
        self.assertEqual(list(stream.push(b"header00" + jpeg[200:] + b"extra")), [jpeg])
        self.assertEqual(list(stream.push(b"header00\xff\xd8corrupt" + jpeg)), [jpeg])

    def test_only_target_flows(self):
        packet = Ether() / IP(src=DRONE, dst="192.168.4.100") / UDP(sport=8080, dport=19797) / b"video"
        self.assertEqual(datagram(packet)[1], b"video")
        packet[IP].src = "192.168.4.154"
        self.assertIsNone(datagram(packet))

    def test_pktmon_native_wifi_mislabeled_ethernet(self):
        raw = bytes.fromhex(
            "080100800200000000010200000000020200000000010000aaaa030000000800"
            "45000034a58c400080060000c0a80464c0a80499d3e000357f8f747200000000"
            "8002ffff8a740000020405b40103030801010402"
        )
        with tempfile.TemporaryDirectory() as folder:
            capture = Path(folder) / "pktmon.pcapng"
            with PcapNgWriter(str(capture)) as writer:
                writer.write(Ether(raw))
            rows = list(captured(capture))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][1], ("TCP", "192.168.4.100", 54240, DRONE, 53))

    def test_pcapng_to_two_streams_with_timestamps(self):
        image = BytesIO()
        Image.new("RGB", (32, 24), "green").save(image, "JPEG")
        with tempfile.TemporaryDirectory() as folder:
            capture = Path(folder) / "simulated.pcapng"
            with PcapNgWriter(str(capture)) as writer:
                for index in range(3):
                    for port in (19797, 19798):
                        packet = (Ether(src="02:00:00:00:00:01", dst="02:00:00:00:00:02") /
                                  IP(src=DRONE, dst="192.168.4.100") /
                                  UDP(sport=8080, dport=port) / (b"header00" + image.getvalue()))
                        packet.time = 1000 + index * 0.1
                        writer.write(packet)
            output = Path(folder) / "analysis"
            analyze(captured(capture), output, [8])
            report = json.loads((output / "resumo.json").read_text())
            self.assertEqual(len(report["jpeg_candidates"]), 2)
            for stream in report["jpeg_candidates"].values():
                self.assertEqual(stream["resolutions"], {"32x24": 3})
                self.assertAlmostEqual(stream["received_fps"], 10, places=3)


if __name__ == "__main__":
    unittest.main()
