"""Command line: run, verify, replay, demo."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from agentchaos import __version__
from agentchaos.audit import AuditChain, AuditError
from agentchaos.harness import replay_compare, run_scenario
from agentchaos.report import diff_chains, summarize
from agentchaos.scenarios import PROFILES, SCENARIOS


def _render_run(report: dict) -> str:
    stats = report["stats"]
    succeeded = sum(1 for status in report["statuses"].values() if status == "succeeded")
    lines = [
        f"scenario {report['scenario']} | profile {report['profile']} | seed {report['seed']}",
        f"completed: {report['completed']} ({succeeded}/{len(report['statuses'])} operations succeeded)",
        (
            f"attempts {stats['attempts']} | retries {stats['retries']} | "
            f"injected {stats['injected']} | corrupted detected {stats['corrupted_detected']}"
        ),
        (
            f"audit {report['audit']['entries']} entries | verified {report['audit']['verified']} | "
            f"head {report['audit']['head_hash'][:16]}..."
        ),
        "statuses: " + ", ".join(f"{name}={status}" for name, status in report["statuses"].items()),
        "invariants:",
    ]
    for item in report["invariants"]:
        lines.append(f"  [{'PASS' if item['passed'] else 'FAIL'}] {item['name']}: {item['detail']}")
    return "\n".join(lines)


def _cmd_run(args: argparse.Namespace) -> int:
    # Keep the default actor so a saved chain is byte-identical to `replay` output
    # for the same scenario, profile, and seed.
    chain = AuditChain() if args.audit else None
    try:
        report = run_scenario(args.scenario, args.profile, seed=args.seed, audit=chain)
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from exc
    if chain is not None:
        try:
            report["audit"]["path"] = str(chain.save(args.audit))
        except (OSError, ValueError) as exc:
            raise SystemExit(f"error: cannot write audit: {exc}") from exc
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(_render_run(report))
    return 0 if report["passed"] else 1


def _cmd_verify(args: argparse.Namespace) -> int:
    try:
        chain = AuditChain.load(args.audit)
    except AuditError as exc:
        raise SystemExit(f"error: {exc}") from exc
    report = chain.verify()
    payload = {"path": str(Path(args.audit)), **report.as_dict()}
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(
            f"valid: {report.ok} | {report.checked} entries | head {report.head_hash[:16]}..."
            + (f"\nfirst failure: {report.failure}" if report.failure else "")
        )
    return 0 if report.ok else 1


def _cmd_replay(args: argparse.Namespace) -> int:
    try:
        report = replay_compare(args.scenario, args.profile, seed=args.seed)
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from exc
    if args.json:
        print(json.dumps({
            "scenario": report["scenario"],
            "profile": report["profile"],
            "seed": report["seed"],
            "deterministic": report["deterministic"],
            "entries": report["entries"],
            "head_hash": report["head_hash"],
        }, indent=2))
    else:
        print(
            f"deterministic: {report['deterministic']} | scenario {report['scenario']} | "
            f"profile {report['profile']} | seed {report['seed']}"
        )
        print(f"{report['entries']} entries | head {report['head_hash'][:16]}...")
    return 0 if report["deterministic"] else 1


def _load_or_exit(path: str) -> AuditChain:
    try:
        return AuditChain.load(path)
    except AuditError as exc:
        raise SystemExit(f"error: {exc}") from exc


def _render_report(report: dict) -> str:
    lines = [
        (
            f"verified: {report['verified']} | {report['entries']} entries | "
            f"head {report['head_hash'][:16]}..."
        ),
    ]
    if report["failure"]:
        lines.append(f"first failure: {report['failure']}")
    lines.append("steps:")
    if not report["steps"]:
        lines.append("  (none)")
    for name, info in report["steps"].items():
        injected = ", ".join(f"{kind}={count}" for kind, count in info["injected"].items())
        lines.append(
            f"  {name:<12} status={info['status']!s:<10} attempts={info['attempts']} "
            f"retries={info['retries']} corrupted_detected={info['corrupted_detected']} "
            f"validator_errors={info['validator_errors']} injected=[{injected}]"
        )
    actions = ", ".join(f"{action}={count}" for action, count in sorted(report["actions"].items()))
    lines.append(f"actions: {actions}")
    faults = ", ".join(f"{kind}={count}" for kind, count in report["faults"].items())
    lines.append(f"faults: {faults} | slow latency {report['slow_latency_ms']} ms")
    return "\n".join(lines)


def _cmd_audit_report(args: argparse.Namespace) -> int:
    chain = _load_or_exit(args.audit)
    report = summarize(chain)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(_render_report(report))
    return 0 if report["verified"] else 1


def _preview(entry: dict | None) -> str:
    if entry is None:
        return "(no entry)"
    text = json.dumps({"action": entry["action"], "payload": entry["payload"]}, sort_keys=True)
    if len(text) > 160:
        text = text[:160] + "..."
    return text


def _cmd_audit_diff(args: argparse.Namespace) -> int:
    left = _load_or_exit(args.left)
    right = _load_or_exit(args.right)
    report = diff_chains(left, right)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        if report["identical"]:
            print(f"identical: True | {report['entries']} entries")
        else:
            suffix = f" ({report['reason']})" if report.get("reason") else ""
            print(f"identical: False | first divergence at entry {report['diverge_at']}{suffix}")
            print(f"  left:  {_preview(report['left'])}")
            print(f"  right: {_preview(report['right'])}")
    return 0 if report["identical"] else 1


def _cmd_demo(args: argparse.Namespace) -> int:
    rows = []
    matrix_passed = True
    for scenario in SCENARIOS:
        for profile in PROFILES:
            report = run_scenario(scenario, profile)
            matrix_passed = matrix_passed and report["passed"]
            rows.append(report)
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0 if matrix_passed else 1

    print(f"{'scenario':<10} {'profile':<12} {'passed':<7} {'completed':<10} {'attempts':<9} {'retries':<8} head")
    for report in rows:
        print(
            f"{report['scenario']:<10} {report['profile']:<12} {report['passed']!s:<7} "
            f"{report['completed']!s:<10} {report['stats']['attempts']:<9} "
            f"{report['stats']['retries']:<8} {report['audit']['head_hash'][:12]}..."
        )
    return 0 if matrix_passed else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentchaos", description="Deterministic fault injection with a SHA-256 audit chain."
    )
    parser.add_argument("--version", action="version", version=f"agentchaos {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run one scenario under a fault profile")
    run.add_argument("--scenario", choices=tuple(SCENARIOS), default="invoice")
    run.add_argument("--profile", choices=tuple(PROFILES), default="resilient")
    run.add_argument("--seed", type=int, default=None)
    run.add_argument("--audit", default=None, help="write the audit chain to this path")
    run.add_argument("--json", action="store_true")
    run.set_defaults(func=_cmd_run)

    verify = sub.add_parser("verify", help="verify an audit file (exit 1 if tampered)")
    verify.add_argument("audit")
    verify.add_argument("--json", action="store_true")
    verify.set_defaults(func=_cmd_verify)

    replay = sub.add_parser("replay", help="run twice and compare audit payloads")
    replay.add_argument("--scenario", choices=tuple(SCENARIOS), default="invoice")
    replay.add_argument("--profile", choices=tuple(PROFILES), default="hostile")
    replay.add_argument("--seed", type=int, default=None)
    replay.add_argument("--json", action="store_true")
    replay.set_defaults(func=_cmd_replay)

    audit = sub.add_parser("audit", help="summarize or diff saved audit chains")
    audit_sub = audit.add_subparsers(dest="audit_command", required=True)

    audit_report = audit_sub.add_parser("report", help="per-step attempts, faults, and verdict")
    audit_report.add_argument("audit")
    audit_report.add_argument("--json", action="store_true")
    audit_report.set_defaults(func=_cmd_audit_report)

    audit_diff = audit_sub.add_parser("diff", help="first divergent entry between two chains")
    audit_diff.add_argument("left")
    audit_diff.add_argument("right")
    audit_diff.add_argument("--json", action="store_true")
    audit_diff.set_defaults(func=_cmd_audit_diff)

    demo = sub.add_parser("demo", help="run every scenario/profile combination")
    demo.add_argument("--json", action="store_true")
    demo.set_defaults(func=_cmd_demo)
    from .byok.cli import add_commands as _add_byok

    _add_byok(sub)
    return parser


def entrypoint(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


def main() -> None:
    raise SystemExit(entrypoint())


if __name__ == "__main__":
    main()
