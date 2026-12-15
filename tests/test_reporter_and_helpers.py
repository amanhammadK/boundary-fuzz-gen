"""Unit tests for reporter formatters and low-level analyzer/boundary helpers."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from boundary_fuzz_gen.analyzer import (
    analyze_file,
    discover_python_files,
    parse_type_annotation,
    resolve_module_name,
)
from boundary_fuzz_gen.boundaries import BoundaryProfile, baseline_case
from boundary_fuzz_gen.coverage_gaps import find_coverage_gaps
from boundary_fuzz_gen.generator import generate_tests_for_module
from boundary_fuzz_gen.reporter import (
    format_coverage_gaps_json,
    format_coverage_gaps_text,
    format_generation_summary_json,
    format_inspect_json,
    format_inspect_text,
)


def test_resolve_module_name_and_discover_python_files(tmp_path: Path) -> None:
    pkg = tmp_path / "alpha"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    mod = pkg / "worker.py"
    mod.write_text("def run() -> None:\n    pass\n", encoding="utf-8")
    (pkg / "test_worker.py").write_text("def test_x() -> None:\n    pass\n", encoding="utf-8")

    assert resolve_module_name(mod) == "alpha.worker"
    assert resolve_module_name(pkg / "__init__.py") == "alpha"

    all_files = discover_python_files(pkg, exclude_tests=False)
    no_tests = discover_python_files(pkg, exclude_tests=True)
    assert len(all_files) == 3
    assert len(no_tests) == 2


def test_baseline_case_for_nested_and_special_types() -> None:
    for expr, expected_sub in [
        ("int", "1"),
        ("float", "1.5"),
        ("str", "'sample'"),
        ("bool", "True"),
        ("Path", "Path("),
        ("datetime", "datetime("),
        ("date", "date("),
        ("list[str]", "['sample']"),
        ("dict[str, int]", "{'sample': 1}"),
        ("set[int]", "{1}"),
        ("tuple[int, str]", "(1, 'sample')"),
        ("Literal['ok', 'err']", "'ok'"),
        ("Optional[int]", "1"),
    ]:
        spec = parse_type_annotation(ast.parse(expr, mode="eval").body)
        case = baseline_case(spec)
        assert expected_sub in case.expr


def test_reporter_text_and_json_outputs(tmp_path: Path) -> None:
    mod = tmp_path / "demo.py"
    mod.write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()

    mspec = analyze_file(mod)
    assert "def add(a: int, b: int) -> int" in format_inspect_text(
        [mspec], profile=BoundaryProfile.MINIMAL
    )
    insp_json = json.loads(format_inspect_json([mspec], profile=BoundaryProfile.MINIMAL))
    assert insp_json["modules"][0]["module_name"] == "demo"

    gen = generate_tests_for_module(mspec)
    gen_json = json.loads(format_generation_summary_json([gen], ["test_demo_boundaries.py"]))
    assert gen_json["modules_generated"] == 1
    assert gen_json["written_files"] == ["test_demo_boundaries.py"]

    report = find_coverage_gaps(mod, tests_dir)
    assert "Untested public functions:" in format_coverage_gaps_text(report)
    rep_json = json.loads(format_coverage_gaps_json(report))
    assert rep_json["untested_count"] == 1
