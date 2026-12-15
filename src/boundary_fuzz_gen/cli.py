"""Command-line interface for boundary-fuzz-gen."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from boundary_fuzz_gen import __version__
from boundary_fuzz_gen.analyzer import analyze_path
from boundary_fuzz_gen.boundaries import BoundaryProfile
from boundary_fuzz_gen.coverage_gaps import find_coverage_gaps
from boundary_fuzz_gen.generator import (
    DEFAULT_ALLOWED_EXCEPTIONS,
    GeneratorConfig,
    generate_tests_for_module,
    write_generated_tests,
)
from boundary_fuzz_gen.reporter import (
    format_coverage_gaps_json,
    format_coverage_gaps_text,
    format_generation_summary_json,
    format_inspect_json,
    format_inspect_text,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="boundary-fuzz-gen",
        description=(
            "Type-annotation-driven pytest boundary and edge-case test scaffold "
            "generator and static coverage-gap analyzer for Python modules."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- generate ---
    gen = subparsers.add_parser(
        "generate",
        help="Generate runnable pytest parametrized boundary tests for a file or directory.",
    )
    gen.add_argument("target", help="Python source file or package directory to analyze.")
    gen.add_argument(
        "-o",
        "--output",
        help="Write generated tests to a single output file (for a single source file).",
    )
    gen.add_argument(
        "--output-dir",
        help="Directory where generated test_<module>_boundaries.py files are written.",
    )
    gen.add_argument(
        "--src-root",
        help="Explicit import root directory (e.g. src/) used to compute module import paths.",
    )
    gen.add_argument(
        "--profile",
        choices=[p.value for p in BoundaryProfile],
        default=BoundaryProfile.STANDARD.value,
        help="Boundary value intensity profile (default: standard).",
    )
    gen.add_argument(
        "--strategy",
        choices=["ofat", "cartesian"],
        default="ofat",
        help="Multi-parameter combination strategy: ofat or cartesian (default: ofat).",
    )
    gen.add_argument(
        "--max-cases",
        type=int,
        default=64,
        help="Maximum parametrized cases per function (default: 64).",
    )
    gen.add_argument(
        "--strict",
        action="store_true",
        help="Do not catch expected guard exceptions; require every case to return normally.",
    )
    gen.add_argument(
        "--allow-exceptions",
        help=(
            "Comma-separated exception names treated as expected input rejections "
            "(default: ValueError,TypeError,ZeroDivisionError,OverflowError,"
            "KeyError,IndexError,FileNotFoundError,OSError)."
        ),
    )
    gen.add_argument(
        "--only",
        action="append",
        default=[],
        help="Generate tests only for the specified function name (repeatable).",
    )
    gen.add_argument(
        "--include-private",
        action="store_true",
        help="Include private functions starting with a leading underscore.",
    )
    gen.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow overwriting existing test files when writing to --output or --output-dir.",
    )
    gen.add_argument(
        "--format",
        choices=["code", "json"],
        default="code",
        help="Output format for stdout when not writing a single file (default: code).",
    )

    # --- inspect ---
    insp = subparsers.add_parser(
        "inspect",
        help="Inspect discovered functions, parsed type annotations, and planned case counts.",
    )
    insp.add_argument("target", help="Python source file or directory to inspect.")
    insp.add_argument(
        "--src-root",
        help="Explicit import root directory used to compute module names.",
    )
    insp.add_argument(
        "--profile",
        choices=[p.value for p in BoundaryProfile],
        default=BoundaryProfile.STANDARD.value,
        help="Boundary profile for estimating case counts (default: standard).",
    )
    insp.add_argument(
        "--strategy",
        choices=["ofat", "cartesian"],
        default="ofat",
        help="Combination strategy for estimating case counts (default: ofat).",
    )
    insp.add_argument(
        "--max-cases",
        type=int,
        default=64,
        help="Maximum cases per function (default: 64).",
    )
    insp.add_argument(
        "--include-private",
        action="store_true",
        help="Include private functions starting with a leading underscore.",
    )
    insp.add_argument(
        "--include-methods",
        action="store_true",
        help="Include instance methods in addition to functions, staticmethods, and classmethods.",
    )
    insp.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text).",
    )

    # --- coverage-gaps ---
    gaps = subparsers.add_parser(
        "coverage-gaps",
        help="Detect untested public functions against an existing tests/ directory.",
    )
    gaps.add_argument("source", help="Source file or directory containing public Python modules.")
    gaps.add_argument(
        "--tests",
        default="tests",
        help="Path to the existing tests directory or test file (default: tests).",
    )
    gaps.add_argument(
        "--src-root",
        help="Explicit import root directory used to resolve module names.",
    )
    gaps.add_argument(
        "--include-methods",
        action="store_true",
        help="Also track public class instance methods.",
    )
    gaps.add_argument(
        "--fail-on-gaps",
        action="store_true",
        help="Exit with code 1 if any untested public function is found.",
    )
    gaps.add_argument(
        "--fail-under",
        type=float,
        default=None,
        help="Exit with code 1 if public function coverage percentage is below this threshold.",
    )
    gaps.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text).",
    )

    return parser


def _cmd_generate(args: argparse.Namespace) -> int:
    target = Path(args.target)
    if not target.exists():
        print(f"Error: target path does not exist: {target}", file=sys.stderr)
        return 2
    if args.max_cases < 1:
        print("Error: --max-cases must be at least 1", file=sys.stderr)
        return 2
    if args.output and args.output_dir:
        print("Error: specify either --output or --output-dir, not both", file=sys.stderr)
        return 2

    modules = analyze_path(
        target,
        src_root=args.src_root,
        include_private=args.include_private,
        include_methods=False,
        exclude_tests=target.is_dir(),
    )
    if not modules:
        print(f"Error: no Python files found at: {target}", file=sys.stderr)
        return 1

    parse_errors = [m for m in modules if m.parse_error is not None]
    valid_modules = [m for m in modules if m.parse_error is None]
    for mod in parse_errors:
        print(f"Warning: skipping {mod.file_path}: {mod.parse_error}", file=sys.stderr)

    if not valid_modules:
        print("Error: all discovered Python files failed to parse.", file=sys.stderr)
        return 1

    allowed = DEFAULT_ALLOWED_EXCEPTIONS
    if args.allow_exceptions:
        parsed_exc = tuple(
            e.strip() for e in args.allow_exceptions.split(",") if e.strip().isidentifier()
        )
        if not parsed_exc:
            print("Error: --allow-exceptions contained no valid exception names", file=sys.stderr)
            return 2
        allowed = parsed_exc

    config = GeneratorConfig(
        profile=BoundaryProfile(args.profile),
        strategy=args.strategy,
        max_cases=args.max_cases,
        strict=args.strict,
        allowed_exceptions=allowed,
        only_functions=tuple(args.only),
    )

    generated = [generate_tests_for_module(mod, config) for mod in valid_modules]

    if args.output:
        if len(generated) > 1:
            print(
                "Error: --output requires a single source file; use --output-dir for directories.",
                file=sys.stderr,
            )
            return 2
        dest = Path(args.output)
        if dest.exists() and not args.overwrite:
            print(
                f"Error: refusing to overwrite existing file: {dest} (use --overwrite)",
                file=sys.stderr,
            )
            return 1
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(generated[0].code, encoding="utf-8")
        if args.format == "json":
            print(format_generation_summary_json(generated, [str(dest)]))
        else:
            print(
                f"Wrote {dest} ({len(generated[0].functions_generated)} function(s), "
                f"{generated[0].total_cases} case(s))"
            )
        return 0

    if args.output_dir:
        try:
            written = write_generated_tests(generated, args.output_dir, overwrite=args.overwrite)
        except FileExistsError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if args.format == "json":
            print(format_generation_summary_json(generated, [str(p) for p in written]))
        else:
            for item, path in zip(generated, written, strict=True):
                print(
                    f"Wrote {path} ({len(item.functions_generated)} function(s), "
                    f"{item.total_cases} case(s))"
                )
        return 0

    # Print to stdout
    if args.format == "json":
        print(format_generation_summary_json(generated))
    else:
        for idx, item in enumerate(generated):
            if idx > 0:
                print(f"\n# --- {item.suggested_test_filename} ---\n")
            sys.stdout.write(item.code)
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    target = Path(args.target)
    if not target.exists():
        print(f"Error: target path does not exist: {target}", file=sys.stderr)
        return 2
    if args.max_cases < 1:
        print("Error: --max-cases must be at least 1", file=sys.stderr)
        return 2

    modules = analyze_path(
        target,
        src_root=args.src_root,
        include_private=args.include_private,
        include_methods=args.include_methods,
        exclude_tests=target.is_dir(),
    )
    if not modules:
        print(f"Error: no Python files found at: {target}", file=sys.stderr)
        return 1

    profile = BoundaryProfile(args.profile)
    if args.format == "json":
        print(
            format_inspect_json(
                modules,
                profile=profile,
                strategy=args.strategy,
                max_cases=args.max_cases,
            )
        )
    else:
        print(
            format_inspect_text(
                modules,
                profile=profile,
                strategy=args.strategy,
                max_cases=args.max_cases,
            )
        )
    return 0


def _cmd_coverage_gaps(args: argparse.Namespace) -> int:
    source = Path(args.source)
    tests = Path(args.tests)
    if not source.exists():
        print(f"Error: source path does not exist: {source}", file=sys.stderr)
        return 2
    if not tests.exists():
        print(f"Error: tests path does not exist: {tests}", file=sys.stderr)
        return 2
    if args.fail_under is not None and not (0.0 <= args.fail_under <= 100.0):
        print("Error: --fail-under must be between 0 and 100", file=sys.stderr)
        return 2

    report = find_coverage_gaps(
        source,
        tests,
        src_root=args.src_root,
        include_methods=args.include_methods,
    )

    if args.format == "json":
        print(format_coverage_gaps_json(report))
    else:
        print(format_coverage_gaps_text(report))

    if args.fail_on_gaps and report.untested_count > 0:
        return 1
    if args.fail_under is not None and (report.coverage_ratio * 100.0) < args.fail_under:
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning a process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "generate":
        return _cmd_generate(args)
    if args.command == "inspect":
        return _cmd_inspect(args)
    if args.command == "coverage-gaps":
        return _cmd_coverage_gaps(args)

    parser.print_help(sys.stderr)
    return 2
