"""Evaluate a local MiDaS ONNX model against the TUM RGB-D depth references."""

import argparse
import json
from pathlib import Path

from aero_depth import evaluate_tum_rgbd_depth


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True,
                        help="TUM sequence containing rgb.txt, depth.txt, rgb/ and selected depth/")
    parser.add_argument("--model", type=Path,
                        default=Path("modelos/midas/model-small.onnx"))
    parser.add_argument("--count", type=int, default=24)
    parser.add_argument("--pixel-stride", type=int, default=8)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = evaluate_tum_rgbd_depth(args.dataset, args.model, args.count, args.pixel_stride)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "frames"}, indent=2))


if __name__ == "__main__":
    main()
