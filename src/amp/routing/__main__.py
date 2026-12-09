"""Project commands that delegate robot evaluation to the original AMP CLI."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from amp.routing.config import POLICIES, RoutingConfig
from amp.routing.policy import RulePolicy


def evaluation_command(config, *, tasks, episodes, output, timeout_s=900):
    if episodes < 1 or timeout_s < 1:
        raise ValueError("episodes and timeout must be positive")
    command = [sys.executable, "-m", "amp", "eval", "capgym", "--corpus", "robosuite",
               "--harness", "amp1_basic", "--model", config.cheap_model,
               "--reasoning", config.cheap_reasoning, "--gpus", "0", "--slots-per-gpu", "1",
               "--episodes", str(episodes), "--output", str(Path(output).resolve()),
               "--episode-timeout-s", str(timeout_s), "--max-retries", "0"]
    for task in tasks:
        command.extend(["--task", task])
    return command


def demo(config):
    """Synthetic routing inputs only: never present these as robot performance results."""
    policy = RulePolicy(config)
    messages = [{"role": "user", "content": [{"type": "text", "text": "Pick up the cube"}]}]
    decisions = []
    for error in (None, True, True, False):
        if error is not None:
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": str(len(messages)),
                 "is_error": error, "content": "synthetic tool result"}]})
        decisions.append(policy.choose(messages).to_dict())
    return {"synthetic": True, "robot_evaluation": False, "config_sha256": config.sha256,
            "decisions": decisions}


def write_manifest(output, manifest):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    target = output / "routing_manifest.json"
    if target.exists():
        if json.loads(target.read_text()) != manifest:
            raise ValueError("run configuration changed; use a new output directory")
    else:
        # Exclusive creation prevents two launchers from silently replacing a manifest.
        with target.open("x", encoding="utf-8") as stream:
            json.dump(manifest, stream, indent=2)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=os.environ.get("AMP_ROUTING_CONFIG", "configs/routing.yaml"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="exercise the policy with explicitly synthetic tool results")
    sub.add_parser("check", help="run upstream hardware and sandbox checks without model calls")
    api_smoke = sub.add_parser("api-smoke", help="make two small live model calls to test vision, tools and handoff")
    api_smoke.add_argument("--image", type=Path, default=Path(".local/simulator-smoke.png"))
    api_smoke.add_argument("--max-tokens", type=int, default=256,
                           help="per-call output budget (some gateway thinking models need more)")
    report = sub.add_parser("report", help="summarize original AMP episode records and traces")
    report.add_argument("run", type=Path)
    evaluation = sub.add_parser("eval", help="delegate a routed run to amp eval capgym")
    evaluation.add_argument("--policy", choices=POLICIES, default="adaptive")
    evaluation.add_argument("--task", action="append", default=[])
    evaluation.add_argument("--episodes", type=int, default=2)
    evaluation.add_argument("--timeout-s", type=int, default=900)
    evaluation.add_argument("--output", type=Path, required=True)
    evaluation.add_argument("--dry-run", action="store_true")
    primitive = sub.add_parser("primitives", help="evaluate simpler project-specific robot tasks")
    primitive.add_argument("--policy", choices=POLICIES, default="cheap")
    primitive.add_argument("--task", action="append", default=[])
    primitive.add_argument("--episodes", type=int, default=1)
    primitive.add_argument("--timeout-s", type=int, default=180)
    primitive.add_argument("--output", type=Path, required=True)
    primitive.add_argument("--dry-run", action="store_true")
    manipulation = sub.add_parser("manipulation", help="native longer tasks with paired simulator resets")
    manipulation.add_argument("--policy", choices=POLICIES, default="strong")
    manipulation.add_argument("--harness", choices=("amp1_basic", "amp1_assistive", "amp1_basic_noperc"), default="amp1_assistive")
    manipulation.add_argument("--task", action="append", default=[])
    manipulation.add_argument("--episodes", type=int, default=1)
    manipulation.add_argument("--episode-start", type=int, default=0)
    manipulation.add_argument("--timeout-s", type=int, default=300)
    manipulation.add_argument("--output", type=Path, required=True)
    manipulation.add_argument("--dry-run", action="store_true")
    stage_benchmark = sub.add_parser("stage-benchmark", help="paired long-task baselines and stage routing")
    stage_benchmark.add_argument("--output", type=Path, required=True)
    stage_benchmark.add_argument("--timeout-s", type=int, default=300)
    stage_benchmark.add_argument("--dry-run", action="store_true")
    stage_report = sub.add_parser("stage-report", help="compare the native stage benchmark records")
    stage_report.add_argument("run", type=Path)
    variant_benchmark = sub.add_parser("variant-benchmark", help="36 episodes across four cube-task families")
    variant_benchmark.add_argument("--output", type=Path, required=True)
    variant_benchmark.add_argument("--timeout-s", type=int, default=300)
    variant_benchmark.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        config = RoutingConfig.read(args.config)
        if args.command == "variant-benchmark":
            from amp.routing.variant_benchmark import run
            result = run(args.config, args.output, timeout_s=args.timeout_s, dry_run=args.dry_run)
            if isinstance(result, dict):
                print(json.dumps(result, indent=2))
                return 0
            return result
        if args.command in ("stage-benchmark", "stage-report"):
            from amp.routing.stage_benchmark import compare, run
            result = (compare(args.run) if args.command == "stage-report" else
                      run(args.config, args.output, timeout_s=args.timeout_s, dry_run=args.dry_run))
            if isinstance(result, dict):
                print(json.dumps(result, indent=2))
                return 0
            return result
        if args.command == "demo":
            print(json.dumps(demo(config), indent=2))
            return 0
        if args.command == "api-smoke":
            from amp.routing.api_smoke import run
            result = run(config, args.image, max_tokens=args.max_tokens)
            output = Path(".local/tamu-api-smoke.json")
            output.parent.mkdir(exist_ok=True)
            output.write_text(json.dumps(result, indent=2))
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "check":
            # doctor defaults to RoboLab; skip that absent backend and all paid model calls.
            env = dict(os.environ)
            env.pop("AMP_ROUTING_CONFIG", None)
            return subprocess.call([sys.executable, "-m", "amp", "doctor", "--skip", "robolab",
                                    "--skip", "model"], env=env)
        if args.command == "report":
            from amp.routing.report import summarize
            print(json.dumps(summarize(args.run), indent=2))
            return 0
        if args.command == "manipulation":
            from amp.routing.manipulation import run
            result = run(args.config, policy=args.policy, tasks=args.task, episodes=args.episodes, harness=args.harness,
                         episode_start=args.episode_start, timeout_s=args.timeout_s,
                         output=args.output, dry_run=args.dry_run)
            if isinstance(result, dict):
                print(json.dumps(result, indent=2))
                return 0
            return result
        if args.command == "primitives":
            from amp.routing.primitives import run
            result = run(args.config, policy=args.policy, tasks=args.task, episodes=args.episodes,
                         timeout_s=args.timeout_s, output=args.output, dry_run=args.dry_run)
            if isinstance(result, dict):
                print(json.dumps(result, indent=2))
                return 0
            return result
        config = replace(config, policy=args.policy)
        command = evaluation_command(config, tasks=args.task or ["cube_lifting"],
                                     episodes=args.episodes, output=args.output,
                                     timeout_s=args.timeout_s)
        manifest = {"routing": config.to_dict(), "routing_sha256": config.sha256,
                    "command": command}
        if args.dry_run:
            print(json.dumps(manifest, indent=2))
            return 0
        if not os.environ.get("ANTHROPIC_API_KEY") and not os.environ.get("AMP_MODELS_FILE"):
            parser.error("configure model credentials in .env and AMP_MODELS_FILE first")
        # Reuse AMP's model resolver to validate gateway credentials before launching a simulator.
        from amp.agents import modelconfig
        from amp.agents.models import get_model
        for name in (config.cheap_model, config.strong_model):
            resolved = modelconfig.resolve(get_model(name))
            if resolved.api_key_env and not resolved.api_key:
                parser.error(f"configure {resolved.api_key_env} in .env first")
        write_manifest(args.output, manifest)
        env = dict(os.environ, AMP_ROUTING_CONFIG=str(Path(args.config).resolve()),
                   AMP_ROUTING_POLICY=config.policy)
        return subprocess.call(command, env=env)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
