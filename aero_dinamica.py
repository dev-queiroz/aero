"""Summarize offline AERO lab traffic and the stability of captured JPEGs."""

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from aero import DRONE, wificam_event


def median_or_none(values):
    return median(values) if values else None


def summarize_lab(entries, phases=()):
    if not entries:
        return {"rows": 0, "flows": [], "first_observed": []}
    start = min(row["unix"] for row in entries)
    groups = defaultdict(list)
    first = {}
    phase_counts = defaultdict(Counter)
    pending = iter(sorted(phases, key=lambda row: row["unix"]))
    boundary = next(pending, None)
    phase = "before_first_marker"
    for row in sorted(entries, key=lambda row: row["unix"]):
        while boundary and row["unix"] >= boundary["unix"]:
            phase = boundary["phase"]
            boundary = next(pending, None)
        direction = row["direction"]
        port = row["server_port"]
        server = (row["server_ip"], port)
        peer = (row["peer_ip"], row["peer_port"])
        source, target = (server, peer) if direction == "tx" else (peer, server)
        payload = bytes.fromhex(row["hex"])
        expected_ip = DRONE if server[0] == "127.0.0.1" else server[0]
        classified_source = (expected_ip, port) if direction == "tx" else source
        classified_target = (expected_ip, port) if direction != "tx" else target
        event = (wificam_event(("UDP", *classified_source, *classified_target), payload)
                 if direction in ("rx", "tx") else
                 "rejected_peer" if direction == "rejected" else direction)
        if event is None:
            if port == 8090:
                event = "udp_8090_unclassified"
            elif direction == "tx" and len(payload) > 8:
                event = "simulator_video_fragment"
            else:
                event = "unclassified"
        key = (direction, source, target, event)
        groups[key].append((row["unix"], payload))
        phase_counts[phase][f"{direction}:{port}:{event}"] += 1
        if key not in first:
            first[key] = {"seconds": row["unix"] - start, "direction": direction,
                          "source": source, "destination": target, "event": event,
                          "first_payload_hex": payload.hex()}
    flows = []
    for key, rows in groups.items():
        direction, source, target, event = key
        times = [row[0] for row in rows]
        intervals = [b - a for a, b in zip(times, times[1:])]
        span = times[-1] - times[0]
        bodies = Counter(row[1] for row in rows)
        flows.append(dict(direction=direction, source=source, destination=target, event=event,
                          count=len(rows), first_seconds=times[0] - start, span_seconds=span,
                          active_hz=(len(rows) - 1) / span if span > 0 else None,
                          median_interval_seconds=median_or_none(intervals),
                          sizes=dict(Counter(len(row[1]) for row in rows)),
                          distinct_payloads=len(bodies),
                          common_short_payloads=[{"hex": body.hex(), "count": count}
                                                 for body, count in bodies.most_common(10)
                                                 if len(body) <= 32]))
    return dict(rows=len(entries), flows=flows, first_observed=list(first.values()),
                counts_by_phase={phase: dict(counts) for phase, counts in phase_counts.items()})


def video_stability(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["flow"], row["header_bytes"])].append(row)
    report = []
    for (flow, header), frames in groups.items():
        times = sorted(float(row["unix_seconds"]) for row in frames)
        intervals = sorted(b - a for a, b in zip(times, times[1:]))
        span = times[-1] - times[0]
        per_second = [0] * (math.floor(span) + 1)
        for stamp in times:
            per_second[math.floor(stamp - times[0])] += 1
        report.append(dict(flow=flow, header_bytes=int(header), frames=len(times),
                           resolutions=dict(Counter(f"{row['width']}x{row['height']}" for row in frames)),
                           seconds=span, fps=(len(times) - 1) / span if span else None,
                           median_gap_ms=1000 * median(intervals) if intervals else None,
                           p95_gap_ms=1000 * intervals[math.ceil(len(intervals) * .95) - 1]
                           if intervals else None,
                           max_gap_ms=1000 * intervals[-1] if intervals else None,
                           frames_per_second_window=per_second, loss=None, latency_ms=None))
    return {"streams": report, "loss_reason": "no validated source sequence or denominator",
            "latency_reason": "no source clock"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("lab", "video"))
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--phases", type=Path)
    args = parser.parse_args()
    with args.input.open(encoding="utf-8-sig", newline="") as handle:
        if args.mode == "lab":
            phases = [json.loads(line) for line in args.phases.read_text(encoding="utf-8-sig").splitlines()
                      if line.strip()] if args.phases else []
            summary = summarize_lab([json.loads(line) for line in handle if line.strip()], phases)
        else:
            summary = video_stability(csv.DictReader(handle))
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(summary, output, indent=2)


if __name__ == "__main__":
    main()
