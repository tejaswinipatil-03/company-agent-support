"""Evaluate the real Gemini intent classifier on eval/routing_set.json."""

import argparse
import json
from pathlib import Path
import time

from app.agent import classify_message


def main() -> None:
    parser = argparse.ArgumentParser(description="Test real Gemini intent classifier.")
    parser.add_argument("--delay", type=float, default=4.5, help="Seconds between Gemini calls")
    args = parser.parse_args()

    eval_dir = Path(__file__).resolve().parent
    items = json.loads((eval_dir / "routing_set.json").read_text(encoding="utf-8"))

    correct = 0
    results = []
    for idx, item in enumerate(items):
        if idx > 0 and args.delay > 0:
            time.sleep(args.delay)
        out = classify_message(item["message"])
        predicted = out.get("intent")
        ok = predicted == item["expected_intent"]
        if ok:
            correct += 1
        results.append(
            {
                "id": item["id"],
                "expected": item["expected_intent"],
                "predicted": predicted,
                "correct": ok,
                "message": item["message"],
            }
        )
        print(f"{item['id']}: expected={item['expected_intent']} predicted={predicted} ok={ok}")

    out_path = eval_dir / "results_routing.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nRouting Accuracy: {correct}/{len(items)} ({correct / len(items):.1%})")
    print(f"Saved to: {out_path}")


if __name__ == "__main__":
    main()
