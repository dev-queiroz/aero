"""Evaluate an incremental monocular map against timestamped ground truth."""

import argparse
import json
from pathlib import Path

from aero_vo_eval import evaluate_visual_mapping


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--stride", type=int, default=10)
    parser.add_argument("--max-gt-offset", type=float, default=.02)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = evaluate_visual_mapping(args.dataset, args.stride, args.max_gt_offset)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "trajectory"}, indent=2))


if __name__ == "__main__":
    main()
