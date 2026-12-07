"""Inventory a PktMon capture offline, with ETL appearance deduplication."""

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from aero import ARP, DNS, TCP, UDP, Dot11, datagram, decoded_capture

ETL_PACKET = re.compile(
    r"PktGroupId (\d+), PktNumber (\d+), [^,]+ (\d+), [^,]+ (Tx|Rx)\s*,"
    r"[^,]+, [^,]+ (\d+), [^,]+ (\d+),"
)
HEX_LINE = re.compile(r"^[ \t]*0x[0-9a-fA-F]+:[ \t]+([0-9a-fA-F \t]+)$", re.M)
SIGNATURES = {
    "jpeg_soi": b"\xff\xd8", "jpeg_eoi": b"\xff\xd9",
    "jfif": b"JFIF\0", "exif": b"Exif\0\0",
    "mjpeg_mime": b"multipart/x-mixed-replace", "h264_annex_b_prefix": b"\0\0\x01",
}


def etl_entries(path):
    contents = path.read_text(encoding="utf-16")
    matches = list(ETL_PACKET.finditer(contents))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(contents)
        raw = bytes.fromhex(" ".join(HEX_LINE.findall(contents[match.end():end])))
        yield match.groups(), raw


def inventory(pcap, output, etl=None):
    packets = list(decoded_capture(pcap))
    entries = list(etl_entries(etl)) if etl else []
    if etl and (len(entries) != len(packets) or
                any(raw != packet.original for (_, raw), packet in zip(entries, packets))):
        raise ValueError("PCAPNG e ETL nao correspondem quadro a quadro.")

    output.mkdir(parents=True, exist_ok=True)
    totals = Counter()
    signatures = Counter()
    flows = []
    ports = set()
    seen = set()
    duplicates = []
    raw_counts = Counter()
    groups = defaultdict(list)
    dns_groups = Counter()
    timestamps = []
    with (output / "pacotes.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("frame", "timestamp_unix", "elapsed_seconds", "pkt_group_id", "pkt_number",
                         "appearance", "direction", "component", "edge", "source", "destination",
                         "source_port", "destination_port", "protocol", "frame_bytes", "payload_bytes",
                         "wire_bytes", "wifi_retry", "classification", "dns_id",
                         "dns_questions", "payload_hex"))
        for frame, packet in enumerate(packets, 1):
            metadata = entries[frame - 1][0] if etl else ("",) * 6
            key = metadata[:2]
            if etl and key in seen:
                duplicates.append(frame)
                continue
            seen.add(key)
            raw_counts[packet.original] += 1
            timestamp = packet.time
            timestamps.append(timestamp)
            entry = datagram(packet)
            (proto, src, sport, dst, dport), payload = entry or (("unclassified", "", 0, "", 0), b"")
            if sport or dport:
                ports.add((proto, src, sport))
                ports.add((proto, dst, dport))
            if proto == "TCP":
                kind = "TCP " + str(packet[TCP].flags)
            elif proto == "ARP":
                kind = f"ARP op={packet[ARP].op}"
            elif DNS in packet:
                dns = packet[DNS]
                kind = f"DNS response rcode={dns.rcode} answers={dns.ancount}" if dns.qr else "DNS query"
            else:
                kind = proto
            questions = ""
            dns_id = ""
            if DNS in packet:
                dns_id = packet[DNS].id
                questions = " ".join(f"{q.qname.decode('ascii', 'backslashreplace')}:{q.qtype}"
                                     for q in packet[DNS].qd)
                dns_groups[(kind, questions)] += 1
            retry = int(Dot11 in packet and bool(int(packet[Dot11].FCfield) & 8))
            totals[kind] += 1
            totals["wifi_retry_flag"] += retry
            for label, marker in SIGNATURES.items():
                signatures[label] += int(marker in payload)
            size = len(packet.original)
            groups[(kind, src, dst)].append((timestamp, size, len(payload)))
            writer.writerow((frame, timestamp, timestamp - packets[0].time, *metadata, src, dst,
                             sport or "", dport or "", proto, size, len(payload), packet.wirelen,
                             retry, kind, dns_id, questions, payload.hex()))

    span = float(max(timestamps) - min(timestamps)) if timestamps else 0
    for (kind, src, dst), rows in sorted(groups.items()):
        flows.append(dict(classification=kind, source=src, destination=dst, packets=len(rows),
                          packets_per_capture_second=len(rows) / span if span else None,
                          frame_sizes=dict(sorted(Counter(row[1] for row in rows).items())),
                          payload_sizes=dict(sorted(Counter(row[2] for row in rows).items()))))
    with (output / "portas.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("transport", "ip", "port"))
        writer.writerows(sorted(ports))
    report = dict(raw_frames=len(packets), retained_frames=len(timestamps),
                  etl_verified=bool(etl), removed_pktmon_appearances=duplicates,
                  repeated_raw_frames=sum(total - 1 for total in raw_counts.values()),
                  span_seconds=span, classifications=dict(totals), flows=flows,
                  payload_signature_candidates=dict(signatures),
                  dns=[dict(classification=kind, questions=questions, packets=count)
                       for (kind, questions), count in dns_groups.most_common()])
    (output / "inventario.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--etl-text", type=Path, help="Output from pktmon etl2txt --verbose --hex")
    args = parser.parse_args()
    inventory(args.pcap, args.output, args.etl_text)
