"""Offline packet analysis and receive-only UDP capture for one T6."""

import argparse
import csv
import json
import socket
import time
from collections import Counter
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from PIL import Image
from scapy.error import log_loading


class OfflineScapyFilter:
    def filter(self, record):
        return record.getMessage() != "No libpcap provider available ! pcap won't be used"


# PcapReader reads files directly and the receiver uses Winsock.
_offline_filter = OfflineScapyFilter()
log_loading.addFilter(_offline_filter)
try:
    from scapy.layers.dns import DNS
    from scapy.layers.dot11 import Dot11
    from scapy.layers.inet import IP, TCP, UDP
    from scapy.layers.l2 import ARP, Ether, SNAP
    from scapy.utils import PcapReader
finally:
    log_loading.removeFilter(_offline_filter)

DRONE = "192.168.4.153"
NOTEBOOK = "192.168.4.100"
SOI, EOI = b"\xff\xd8", b"\xff\xd9"
WIFICAM_REQUESTS = {
    b"Bv": "video_start_request", b"Bw": "video_stop_request",
    b"Bx": "camera_rotate_request", b"By": "camera_switch_request",
}
WIFICAM_REPLIES = {
    bytes.fromhex("5500010000000199"): "camera_profile_1",
    bytes.fromhex("5500020000000299"): "camera_profile_2",
}


def wificam_event(flow, payload):
    protocol, src, sport, dst, dport = flow
    if protocol == "UDP":
        if dst == DRONE and dport == 8080:
            return WIFICAM_REQUESTS.get(payload)
        if src == DRONE and sport == 8080:
            return WIFICAM_REPLIES.get(payload)
    return None


class Frames:
    def __init__(self, header):
        self.header = header
        self.buffer = bytearray()

    def push(self, payload):
        self.buffer.extend(payload[self.header:])
        while self.buffer:
            start = self.buffer.find(SOI)
            if start < 0:
                self.buffer[:] = self.buffer[-1:] if self.buffer[-1] == 255 else b""
                return
            del self.buffer[:start]
            end = self.buffer.find(EOI, 2)
            next_start = self.buffer.find(SOI, 2)
            if next_start >= 0 and (end < 0 or next_start < end):
                del self.buffer[:next_start]
                continue
            if end < 0:
                if len(self.buffer) > 8 * 1024 * 1024:
                    self.buffer.clear()
                return
            yield bytes(self.buffer[:end + 2])
            del self.buffer[:end + 2]


def datagram(packet):
    if ARP in packet:
        arp = packet[ARP]
        if DRONE in (arp.psrc, arp.pdst):
            return ("ARP", arp.psrc, 0, arp.pdst, 0), b""
    if IP not in packet:
        return None
    ip = packet[IP]
    if DRONE not in (ip.src, ip.dst):
        return None
    transport = ip.payload
    if isinstance(transport, (UDP, TCP)):
        name = transport.__class__.__name__
        return (name, ip.src, transport.sport, ip.dst, transport.dport), bytes(transport.payload)
    return (f"IP-{ip.proto}", ip.src, 0, ip.dst, 0), b""


def decoded_capture(path):
    with PcapReader(str(path)) as reader:
        for packet in reader:
            original = packet.original
            if getattr(reader, "linktype", 1) == 1 and IP not in packet and ARP not in packet:
                # Some PktMon exports label native 802.11 as Ethernet.
                if len(original) >= 32 and original[0] & 0x0f == 0x08:
                    wifi = Dot11(original)
                    if SNAP in wifi and wifi[SNAP].OUI == 0 and (IP in wifi or ARP in wifi):
                        wifi.time = packet.time
                        wifi.wirelen = packet.wirelen
                        packet = wifi
            yield packet


def captured(path):
    for packet in decoded_capture(path):
        entry = datagram(packet)
        if entry:
            yield float(packet.time), *entry


def received(port, seconds):
    # A wildcard bind would allow reception on an unrelated Windows interface.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2**20)
        listener.bind((NOTEBOOK, port))
        listener.settimeout(0.25)
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            try:
                payload, (host, source_port) = listener.recvfrom(65535)
            except TimeoutError:
                continue
            if host == DRONE:
                yield time.time(), ("UDP", host, source_port, NOTEBOOK, port), payload


class Video:
    def __init__(self, path, header):
        self.path = path
        self.path.mkdir()
        self.frames = Frames(header)
        self.sizes = Counter()
        self.times = []
        self.invalid = 0

    def push(self, timestamp, payload):
        for jpeg in self.frames.push(payload):
            try:
                with Image.open(BytesIO(jpeg), formats=["JPEG"]) as image:
                    image.load()
                    width, height = image.size
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                self.invalid += 1
                continue
            self.sizes[f"{width}x{height}"] += 1
            self.times.append(timestamp)
            name = f"{len(self.times):06d}.jpg"
            (self.path / name).write_bytes(jpeg)
            yield name, width, height

    def summary(self):
        span = self.times[-1] - self.times[0] if len(self.times) > 1 else 0
        return dict(frames=len(self.times), invalid_candidates=self.invalid,
                    resolutions=dict(self.sizes), span_seconds=span,
                    received_fps=(len(self.times) - 1) / span if span > 0 else None,
                    first_frame_unix=self.times[0] if self.times else None,
                    last_frame_unix=self.times[-1] if self.times else None)


def analyze(packets, output, headers):
    output.mkdir(parents=True)
    flows = Counter()
    sizes = Counter()
    short_requests = Counter()
    events = Counter()
    wificam_lengths = {}
    wificam_byte3 = {}
    videos = {}
    with ((output / "quadros.csv").open("w", newline="", encoding="utf-8") as file,
          (output / "wificam_eventos.csv").open("w", newline="", encoding="utf-8") as event_file):
        rows = csv.writer(file)
        rows.writerow(["flow", "header_bytes", "unix_seconds", "jpeg", "width", "height"])
        event_rows = csv.writer(event_file)
        event_rows.writerow(["unix_seconds", "flow", "event", "hex"])
        for timestamp, endpoint, payload in packets:
            protocol, src, sport, dst, dport = endpoint
            flow = f"{protocol}_{src}_{sport}__{dst}_{dport}"
            flows[flow] += 1
            sizes[flow] += len(payload)
            if dst == DRONE and protocol == "UDP" and 0 < len(payload) <= 16:
                short_requests[(flow, payload.hex())] += 1
            event = wificam_event(endpoint, payload)
            if event:
                events[event] += 1
                event_rows.writerow([f"{timestamp:.9f}", flow, event, payload.hex()])
                continue
            if src != DRONE or protocol != "UDP" or not payload or sport == 53:
                continue
            if sport == 8080 and len(payload) > 8:
                wificam_lengths.setdefault(flow, Counter())[len(payload)] += 1
                wificam_byte3.setdefault(flow, Counter())[payload[3]] += 1
            for header in headers:
                key = (flow, header)
                if key not in videos:
                    videos[key] = Video(output / f"{flow}_h{header}", header)
                for name, width, height in videos[key].push(timestamp, payload):
                    rows.writerow([flow, header, f"{timestamp:.9f}", name, width, height])
    report = {
        "flows": {name: {"packets": count, "payload_bytes": sizes[name]}
                  for name, count in flows.items()},
        "short_udp_to_drone": [
            {"flow": flow, "hex": payload, "packets": count}
            for (flow, payload), count in short_requests.items()
        ],
        "jpeg_candidates": {f"{flow}_h{header}": video.summary()
                            for (flow, header), video in videos.items()},
        "wificam_events": dict(events),
        "wificam_udp8080": {
            flow: {"payload_sizes": dict(lengths),
                   "byte3_values": dict(wificam_byte3[flow])}
            for flow, lengths in wificam_lengths.items()
        },
    }
    (output / "resumo.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(output.resolve())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pcap", type=Path)
    source.add_argument("--listen", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--port", type=int, default=19797)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--header", type=int, choices=(0, 8), action="append")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or not 1 <= args.seconds <= 600:
        parser.error("Porta deve estar entre 1 e 65535. Duracao entre 1 e 600 s.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output or Path(__file__).parent / "resultados" / f"analise-{stamp}"
    packets = captured(args.pcap) if args.pcap else received(args.port, args.seconds)
    analyze(packets, output, sorted(set(args.header or [0, 8])))


if __name__ == "__main__":
    main()
