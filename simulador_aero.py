"""UDP fixture for one allowlisted client. The default is Windows loopback."""

import argparse
import csv
import ipaddress
import json
import select
import socket
import struct
import threading
import time
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from statistics import median

from PIL import Image, ImageDraw

from aero import DRONE, NOTEBOOK, analyze

LOOPBACK = "127.0.0.1"
PROFILE = bytes.fromhex("5500020000000299")
HEADER = struct.Struct("!HBBHH")  # Synthetic frame ID, reserved, source, index and count.
FPS = 12


def fragments(frame, camera, size=320):
    image = Image.new("RGB", (352, 240), "#193c53" if camera == 1 else "#623521")
    drawing = ImageDraw.Draw(image)
    drawing.rectangle((22, 27, 330, 211), outline="#b4d8e8", width=2)
    position = (frame * 11) % 230
    drawing.rectangle((39 + position, 115, 87 + position, 162), fill="#f6c867")
    drawing.text((39, 48), f"SIMULACAO / FONTE {camera}", fill="white", font_size=21)
    drawing.text((39, 79), f"Quadro {frame:03d}", fill="white", font_size=17)
    stream = BytesIO()
    image.save(stream, "JPEG", quality=88)
    jpeg = stream.getvalue()
    count = (len(jpeg) + size - 1) // size
    for index in range(count):
        yield HEADER.pack(frame, 0, camera, index, count) + jpeg[index * size:(index + 1) * size]


def serve(output, ready, stop, seconds, bind=LOOPBACK, peer=LOOPBACK, inject_loss=False):
    with ExitStack() as resources:
        log = resources.enter_context((output / "servidor.jsonl").open("w", encoding="utf-8"))
        emission = resources.enter_context((output / "emissao.jsonl").open("w", encoding="utf-8"))
        sockets = {}
        for port in (8080, 8090):
            server = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            # Windows exposes SO_EXCLUSIVEADDRUSE; on Linux the default UDP
            # bind is exclusive unless SO_REUSEADDR is explicitly requested.
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                server.setsockopt(socket.SOL_SOCKET, exclusive, 1)
            server.bind((bind, port))
            sockets[port] = server

        def record(direction, port, address, payload):
            entry = dict(unix=time.time(), direction=direction, server_ip=bind, server_port=port,
                         peer_ip=address[0], peer_port=address[1], size=len(payload), hex=payload.hex())
            print(json.dumps(entry), file=log, flush=True)

        def emit(address, payload):
            sockets[8080].sendto(payload, address)
            record("tx", 8080, address, payload)

        active = None
        camera = 1
        frame = 0
        next_frame = 0
        until = time.monotonic() + seconds
        ready.set()
        while not stop.is_set() and time.monotonic() < until:
            readable, _, _ = select.select(list(sockets.values()), [], [], 0.01)
            for server in readable:
                body, address = server.recvfrom(65535)
                port = server.getsockname()[1]
                record("rx" if address[0] == peer else "rejected", port, address, body)
                if address[0] != peer or port != 8080 or active not in (None, address):
                    continue
                if body == b"Bv":
                    if active is None:
                        next_frame = time.monotonic()
                    active = address
                    emit(address, PROFILE)
                elif active == address and body == b"By":
                    camera = 3 - camera
                elif active == address and body == b"Bw":
                    active = None
            now = time.monotonic()
            if active is None or now < next_frame:
                continue
            next_frame = now + 1 / FPS
            frame += 1
            generated = time.perf_counter_ns()
            packets = list(fragments(frame, camera))
            skipped = len(packets) - 1 if inject_loss and frame in (4, 15) else None
            for index, payload in enumerate(packets):
                if index != skipped:
                    emit(active, payload)
            event = dict(frame=frame, source=camera, generated_ns=generated,
                         expected=len(packets), skipped=skipped)
            print(json.dumps(event), file=emission, flush=True)


def scenario(output):
    """Drive both ports over real Winsock using a synthetic local client."""
    ready = threading.Event()
    stop = threading.Event()
    errors = []
    timeline = []
    counts = {}
    completed = {}

    def worker():
        try:
            serve(output, ready, stop, 8, inject_loss=True)
        except Exception as exc:
            errors.append(exc)
            ready.set()

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        if not ready.wait(3) or errors:
            raise RuntimeError("Simulador nao iniciou") from (errors[0] if errors else None)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.bind((LOOPBACK, 0))
            client.settimeout(0.015)
            port = client.getsockname()[1]

            def send(destination, body):
                client.sendto(body, (LOOPBACK, destination))
                timeline.append((time.time(), ("UDP", NOTEBOOK, port, DRONE, destination), body))

            def collect(seconds):
                until = time.monotonic() + seconds
                while time.monotonic() < until:
                    try:
                        payload, (ip, source_port) = client.recvfrom(65535)
                    except TimeoutError:
                        continue
                    if ip != LOOPBACK or source_port not in (8080, 8090):
                        continue
                    timestamp = time.time()
                    timeline.append((timestamp, ("UDP", DRONE, source_port, NOTEBOOK, port), payload))
                    if source_port == 8080 and len(payload) > HEADER.size:
                        frame, _, _, index, total = HEADER.unpack_from(payload)
                        observed = counts.setdefault(frame, set())
                        observed.add(index)
                        if len(observed) == total:
                            completed[frame] = (timestamp, time.perf_counter_ns())

            send(8090, b"LAB-ONLY")
            collect(0.18)
            assert len(timeline) == 1, "8090 emitted traffic before video start"
            send(8080, b"Bv")
            collect(1.0)
            send(8080, b"By")
            collect(1.0)
            send(8080, b"Bw")
            collect(0.1)
            after_stop = len(timeline)
            collect(0.22)
            assert len(timeline) == after_stop, "Unexpected traffic after server stop"
    finally:
        stop.set()
        thread.join()
    if errors:
        raise RuntimeError("Falha no simulador") from errors[0]

    analysis = output / "recepcao"
    analyze(timeline, analysis, [8])
    emission = [json.loads(line) for line in (output / "emissao.jsonl").read_text().splitlines()]
    measurements = []
    for row in emission:
        frame = row["frame"]
        if frame in completed:
            timestamp, received_ns = completed[frame]
            measurements.append(dict(frame=frame, source=row["source"], unix=timestamp,
                                     latency_ms=(received_ns - row["generated_ns"]) / 1e6))
    report = json.loads((analysis / "resumo.json").read_text(encoding="utf-8"))
    series = next(iter(report["jpeg_candidates"].values()))
    assert series["frames"] == len(measurements), "AERO divergiu do contador da fixture"
    assert {row["source"] for row in measurements} == {1, 2}
    assert len(emission) - len(measurements) == 2
    expected = sum(row["expected"] for row in emission)
    received = sum(len(indices) for indices in counts.values())
    assert expected - received == 2
    stats = dict(mode="simulation", resolution=next(iter(series["resolutions"])),
                 fps_received=series["received_fps"], frames_expected=len(emission),
                 frames_received=len(measurements), missing_frames=len(emission) - len(measurements),
                 fragments_expected=expected, fragments_received=received,
                 missing_fragments=expected - received,
                 latency_ms_median=median(row["latency_ms"] for row in measurements),
                 measurements=measurements)
    (output / "metricas.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    with (output / "cliente.csv").open("w", newline="", encoding="utf-8") as file:
        rows = csv.writer(file)
        rows.writerow(("time_unix", "protocol", "src", "sport", "dst", "dport", "hex"))
        rows.writerows((stamp, *endpoint, body.hex()) for stamp, endpoint, body in timeline)
    print(json.dumps({key: value for key, value in stats.items() if key != "measurements"}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("scenario", "serve"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--seconds", type=int, default=60, choices=range(1, 301), metavar="1..300")
    parser.add_argument("--isolated-peer", type=ipaddress.IPv4Address,
                        help="Dedicated disconnected LAN only, with T6 powered off")
    args = parser.parse_args()
    peer = args.isolated_peer
    if peer and (args.mode != "serve" or peer not in ipaddress.IPv4Network("192.168.4.0/24")
                 or str(peer) in ("192.168.4.0", DRONE, "192.168.4.255")):
        parser.error("Use serve e informe o IPv4 dedicado do Android na rede de laboratorio.")
    args.output.mkdir(parents=True)
    if args.mode == "scenario":
        scenario(args.output)
    else:
        bind = DRONE if peer else LOOPBACK
        print(f"Laboratorio: {bind} UDP 8080/8090", flush=True)
        serve(args.output, threading.Event(), threading.Event(), args.seconds,
              bind=bind, peer=str(peer) if peer else LOOPBACK)


if __name__ == "__main__":
    main()
