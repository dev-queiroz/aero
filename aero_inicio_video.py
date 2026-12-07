"""Internal one-shot video activation. Called inside the PktMon/firewall session."""

import argparse
import json
import socket
import time
from io import BytesIO
from pathlib import Path

from PIL import Image

from aero import DRONE, NOTEBOOK, Frames, WIFICAM_REPLIES


def receive_once(folder, existing_port=0):
    stop = folder / "parar.flag"
    report = dict(requests=0, received=0, foreign=0, seconds=8, stop_reason="limit",
                  camera_switch_requests=0, profile=None)
    frames = Frames(8)
    try:
        with ((folder / "udp-recebido.jsonl").open("x", encoding="utf-8", buffering=1) as raw,
              socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2**20)
            listener.bind((NOTEBOOK, existing_port))
            listener.settimeout(0.2)
            report["local_port"] = listener.getsockname()[1]
            if stop.exists():
                report["stop_reason"] = "operator"
                return
            if not existing_port:
                report["sent_unix"] = time.time()
                listener.sendto(b"Bv", (DRONE, 8080))
                report["requests"] = 1
            deadline = time.monotonic() + report["seconds"]
            while time.monotonic() < deadline:
                if stop.exists():
                    report["stop_reason"] = "operator"
                    break
                try:
                    body, origin = listener.recvfrom(65535)
                except TimeoutError:
                    continue
                if origin != (DRONE, 8080):
                    report["foreign"] += 1
                    if origin[0] == DRONE:
                        report["stop_reason"] = "unexpected_source_port"
                        break
                    continue
                report["received"] += 1
                now = time.time()
                raw.write(json.dumps(dict(unix=now, source=origin[0],
                                           source_port=origin[1], hex=body.hex())) + "\n")
                if body in WIFICAM_REPLIES:
                    report["profile"] = WIFICAM_REPLIES[body]
                elif not report.get("first_jpeg_unix"):
                    for jpeg in frames.push(body):
                        try:
                            with Image.open(BytesIO(jpeg), formats=["JPEG"]) as image:
                                image.load()
                        except (OSError, ValueError, SyntaxError):
                            continue
                        (folder / "primeiro-real.jpg").write_bytes(jpeg)
                        report["first_jpeg_unix"] = now
                        break
                switch_allowed = (report["profile"] == "camera_profile_2" or
                                  (existing_port and report["profile"] != "camera_profile_1"))
                if (switch_allowed and report.get("first_jpeg_unix")
                        and not report["camera_switch_requests"] and not stop.exists()
                        and now - report["first_jpeg_unix"] >= 1.5 and deadline - time.monotonic() >= 2):
                    listener.sendto(b"By", (DRONE, 8080))
                    report["camera_switch_requests"] = 1
                    report["switch_unix"] = time.time()
    except OSError as exc:
        report.update(stop_reason="socket_error", error=str(exc))
    finally:
        (folder / "inicio-video.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture_folder", type=Path)
    parser.add_argument("--janela-supervisionada", action="store_true", required=True)
    parser.add_argument("--porta-existente", type=int, choices=range(1024, 65536), metavar="1024..65535", default=0)
    args = parser.parse_args()
    receive_once(args.capture_folder, args.porta_existente)
