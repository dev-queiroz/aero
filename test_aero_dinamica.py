import unittest

from aero_dinamica import summarize_lab, video_stability


class DynamicAnalysisTests(unittest.TestCase):
    def test_phases_endpoints_rates_and_rejected_peers(self):
        def entry(stamp, direction, port, payload):
            return dict(unix=stamp, direction=direction, server_port=port,
                        server_ip="192.168.4.153", peer_ip="192.168.4.21",
                        peer_port=12000, hex=payload)

        report = summarize_lab([
            entry(10, "rx", 8080, "4276"),
            entry(11, "rx", 8090, "4c4142"),
            entry(11.5, "rx", 8090, "4c4142"),
            entry(12, "rejected", 8080, "4277"),
        ], [{"unix": 10.5, "phase": "preview"}])
        control = report["flows"][1]
        self.assertEqual(control["destination"], ("192.168.4.153", 8090))
        self.assertEqual(control["active_hz"], 2)
        self.assertEqual(report["first_observed"][0]["event"], "video_start_request")
        self.assertEqual(report["first_observed"][2]["event"], "rejected_peer")
        self.assertEqual(report["counts_by_phase"]["preview"]["rx:8090:udp_8090_unclassified"], 2)

    def test_video_gaps_do_not_infer_loss(self):
        flow = dict(flow="sample", header_bytes="8", width="352", height="240")
        result = video_stability([dict(flow, unix_seconds=str(t)) for t in (1, 1.25, 1.5, 3)])
        stream, = result["streams"]
        self.assertEqual(stream["frames_per_second_window"], [3, 0, 1])
        self.assertEqual(stream["median_gap_ms"], 250)
        self.assertEqual(stream["p95_gap_ms"], 1500)
        self.assertIsNone(stream["loss"])
        self.assertIsNone(stream["latency_ms"])


if __name__ == "__main__":
    unittest.main()
