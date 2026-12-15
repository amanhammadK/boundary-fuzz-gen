"""Text and JSON formatters for inspect, generate, and coverage-gaps reports."""

from __future__ import annotations

import json
from typing import Any

from boundary_fuzz_gen.boundaries import BoundaryProfile, build_case_matrix
from boundary_fuzz_gen.models import CoverageGapReport, GeneratedModuleTests, ModuleSpec


def format_inspect_text(
    modules: list[ModuleSpec],
    *,
    profile: BoundaryProfile = BoundaryProfile.STANDARD,
    strategy: str = "ofat",
    max_cases: int = 64,
) -> str:
    """Format AST inspection results as a readable terminal summary."""
    lines: list[str] = []
    total_funcs = 0
    total_cases = 0

    for mod in modules:
        lines.append(f"Module: {mod.module_name} ({mod.file_path})")
        if mod.parse_error:
            lines.append(f"  [PARSE ERROR] {mod.parse_error}")
            lines.append("")
            continue
        if not mod.functions:
            lines.append("  (no matching functions)")
            lines.append("")
            continue

        for fn in mod.functions:
            total_funcs += 1
            cases = build_case_matrix(fn, profile=profile, strategy=strategy, max_cases=max_cases)
            case_count = len(cases) if fn.params else 1
            total_cases += case_count
            status = "callable" if fn.is_directly_callable else "instance-method"
            lines.append(f"  L{fn.lineno:<4} {fn.format_signature()}")
            lines.append(
                f"        status={status} | annotated={fn.has_annotations} | "
                f"planned_cases={case_count}"
            )
        lines.append("")

    lines.append(
        f"Summary: {len(modules)} module(s), {total_funcs} function(s), "
        f"{total_cases} planned boundary case(s) [profile={profile.value}, strategy={strategy}]"
    )
    return "\n".join(lines)


def format_inspect_json(
    modules: list[ModuleSpec],
    *,
    profile: BoundaryProfile = BoundaryProfile.STANDARD,
    strategy: str = "ofat",
    max_cases: int = 64,
) -> str:
    """Serialize AST inspection results and planned case counts as JSON."""
    payload: list[dict[str, Any]] = []
    for mod in modules:
        mod_dict = mod.to_dict()
        for fn, fn_dict in zip(mod.functions, mod_dict["functions"], strict=True):
            cases = build_case_matrix(fn, profile=profile, strategy=strategy, max_cases=max_cases)
            fn_dict["planned_cases"] = len(cases) if fn.params else 1
        payload.append(mod_dict)
    return json.dumps(
        {
            "profile": profile.value,
            "strategy": strategy,
            "modules": payload,
        },
        indent=2,
    )


def format_coverage_gaps_text(report: CoverageGapReport) -> str:
    """Format a CoverageGapReport for terminal output."""
    pct = report.coverage_ratio * 100.0
    lines = [
        f"Source root : {report.source_root}",
        f"Tests root  : {report.tests_root}",
        (
            f"Public API  : {report.tested_count}/{report.total_public} tested "
            f"({pct:.1f}%), {report.untested_count} untested"
        ),
    ]

    if report.parse_errors:
        lines.append("")
        lines.append(f"Parse warnings ({len(report.parse_errors)}):")
        for err in report.parse_errors:
            lines.append(f"  - {err}")

    if report.gaps:
        lines.append("")
        lines.append("Untested public functions:")
        for gap in report.gaps:
            ann_tag = "typed" if gap.has_annotations else "untyped"
            lines.append(f"  - {gap.module_name}:{gap.qualname} (line {gap.lineno}, {ann_tag})")
            lines.append(f"      {gap.signature}")
    else:
        lines.append("")
        lines.append("No untested public functions detected.")

    return "\n".join(lines)


def format_coverage_gaps_json(report: CoverageGapReport) -> str:
    """Serialize a CoverageGapReport to JSON."""
    return json.dumps(report.to_dict(), indent=2)


def format_generation_summary_json(
    generated: list[GeneratedModuleTests],
    written_paths: list[str] | None = None,
) -> str:
    """Serialize generation metadata to JSON."""
    return json.dumps(
        {
            "modules_generated": len(generated),
            "total_cases": sum(g.total_cases for g in generated),
            "written_files": written_paths or [],
            "results": [g.to_dict() for g in generated],
        },
        indent=2,
    )
