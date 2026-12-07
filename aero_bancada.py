"""Read-only T6 video extraction and an audit of the capture's control-plane traffic."""

import argparse
import csv
from ipaddress import IPv4Address
import json
from collections import Counter
from pathlib import Path

from aero import DRONE, NOTEBOOK, analyze, captured, wificam_event
from aero_dinamica import video_stability

VIDEO_PORT = 8080
CONTROL_PORT = 8090


def video_and_audit(packets, counts, findings, peer=NOTEBOOK):
    for timestamp, endpoint, payload in packets:
        transport, source, sport, target, dport = endpoint
        if {source, target} != {DRONE, peer}:
            counts["outside_pair"] += 1
            continue
        counts["packets_between_pair"] += 1
        if transport != "UDP":
            continue
        remote_port = sport if source == DRONE else dport
        if remote_port == CONTROL_PORT or (target == DRONE and remote_port == VIDEO_PORT):
            event = wificam_event(endpoint, payload)
            findings.append(dict(timestamp=timestamp, source=source, source_port=sport,
                                 destination=target, destination_port=dport,
                                 event=event or "unexpected_udp", payload_hex=payload.hex()))
        if source == DRONE and remote_port == VIDEO_PORT:
            counts["inbound_udp8080"] += 1
            yield timestamp, endpoint, payload


def process_capture(pcap, output, peer=NOTEBOOK):
    if peer == DRONE:
        raise ValueError("O IP do cliente deve ser distinto do IP do T6.")
    output.mkdir(parents=True)
    counts = Counter(packets_between_pair=0, inbound_udp8080=0, outside_pair=0)
    findings = []
    analyze(video_and_audit(captured(pcap), counts, findings, peer), output / "recepcao", [8])
    with (output / "recepcao" / "quadros.csv").open(newline="", encoding="utf-8") as handle:
        stability = video_stability(csv.DictReader(handle))
    audit = dict(mode="passive_file_analysis", client_ip=peer, counts=dict(counts),
                 control_or_outbound_video_events=findings,
                 review_required=bool(findings))
    for name, data in (("diagnostico.json", audit), ("estabilidade.json", stability)):
        (output / name).write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"UDP 8080 de entrada: {counts['inbound_udp8080']}; "
          f"fluxos com JPEG: {len(stability['streams'])}; eventos para revisar: {len(findings)}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--peer", type=IPv4Address, default=IPv4Address(NOTEBOOK))
    args = parser.parse_args()
    process_capture(args.pcap, args.output, str(args.peer))
