"""Synthetic subprocess workload: no AMP, model client, robot or credential access."""
import argparse
import json
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--delay", type=float, default=0.1)
    args = parser.parse_args()
    if not 0 <= args.delay <= 5:
        raise ValueError("Synthetic delay must be between zero and five seconds")
    time.sleep(args.delay)
    print(json.dumps({"synthetic_benchmark": True, "simulation_delay_s": args.delay,
                      "model_calls": 0, "simulator_started": False}))


if __name__ == "__main__":
    main()
