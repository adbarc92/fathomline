"""CLI subcommands `bundle` and `verify-bundle` for `assurance-evidence/v1`."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

from fathomline.evidence.bundle import (
    EvidenceError,
    build_evidence_bundle,
    verify_evidence_bundle,
)
from fathomline.gates.gate import GateConfig

EXIT_OK = 0
EXIT_INVALID = 1


def add_bundle_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("run_dir", type=Path, help="persisted run directory to package")
    parser.add_argument("bundle_dir", type=Path, help="destination evidence bundle directory")
    parser.add_argument("--run-id", default=None, help="override run_id (default: run_dir name)")
    parser.add_argument("--git-sha", default=None, help="optional source git commit SHA")
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="optional D6 gate threshold (requires --min-episodes)",
    )
    parser.add_argument(
        "--min-episodes",
        type=int,
        default=None,
        help="optional D6 gate minimum episodes (requires --threshold)",
    )


def add_verify_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("bundle_dir", type=Path, help="evidence bundle directory to verify")
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="print the structured verification result as JSON on stdout",
    )


def run_bundle(args: argparse.Namespace) -> int:
    gate_config: GateConfig | None = None
    if (args.threshold is None) != (args.min_episodes is None):
        print(
            "fathomline bundle: --threshold and --min-episodes must be provided together",
            file=sys.stderr,
        )
        return EXIT_INVALID
    if args.threshold is not None and args.min_episodes is not None:
        try:
            gate_config = GateConfig(threshold=args.threshold, min_episodes=args.min_episodes)
        except ValueError as exc:
            print(f"fathomline bundle: invalid gate: {exc}", file=sys.stderr)
            return EXIT_INVALID

    try:
        out = build_evidence_bundle(
            args.run_dir,
            args.bundle_dir,
            run_id=args.run_id,
            gate_config=gate_config,
            git_sha=args.git_sha,
        )
    except EvidenceError as exc:
        print(f"fathomline bundle: {exc}", file=sys.stderr)
        return EXIT_INVALID

    print(f"bundle written: {out}")
    return EXIT_OK


def run_verify(args: argparse.Namespace) -> int:
    result = verify_evidence_bundle(args.bundle_dir)
    if args.as_json:
        print(json.dumps(dataclasses.asdict(result), indent=2))
    elif result.valid:
        status = "PASS" if result.passed else "FAIL"
        print(
            f"bundle VALID: {result.run_id} ({result.producer_system}, "
            f"verdict={status}, sha256={result.bundle_sha256})"
        )
    else:
        print(f"bundle INVALID: {args.bundle_dir} ({len(result.errors)} error(s))", file=sys.stderr)
        for err in result.errors:
            print(f"  - {err}", file=sys.stderr)
    return EXIT_OK if result.valid else EXIT_INVALID
