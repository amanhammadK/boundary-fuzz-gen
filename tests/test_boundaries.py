"""Tests for boundary value synthesis and case-matrix construction."""

from __future__ import annotations

import ast
from pathlib import Path

from boundary_fuzz_gen.analyzer import analyze_file, parse_type_annotation
from boundary_fuzz_gen.boundaries import (
    BoundaryProfile,
    build_case_matrix,
    edge_cases_for_type,
)


def _edges(expr: str, profile: BoundaryProfile = BoundaryProfile.STANDARD) -> list[str]:
    tspec = parse_type_annotation(ast.parse(expr, mode="eval").body)
    return [c.expr for c in edge_cases_for_type(tspec, profile)]


def test_core_type_edge_cases_cover_required_boundaries() -> None:
    int_edges = _edges("int")
    assert "0" in int_edges
    assert "-1" in int_edges
    assert any("10**" in e for e in int_edges)

    float_edges = _edges("float")
    assert "0.0" in float_edges
    assert "float('nan')" in float_edges
    assert "float('inf')" in float_edges
    assert "float('-inf')" in float_edges

    str_edges = _edges("str")
    assert "''" in str_edges
    assert any("\\u202e" in e for e in str_edges)
    assert any("10000" in e for e in str_edges)

    bool_edges = _edges("bool")
    assert set(bool_edges) == {"False", "True"}

    list_edges = _edges("list[int]")
    assert "[]" in list_edges
    assert any("* 1000" in e for e in list_edges)

    dict_edges = _edges("dict[str, int]")
    assert "{}" in dict_edges

    opt_edges = _edges("Optional[int]")
    assert "None" in opt_edges
    assert "0" in opt_edges
    assert "-1" in opt_edges

    lit_edges = _edges("Literal['read', 'write', 42]")
    assert lit_edges == ["'read'", "'write'", "42"]


def test_path_and_datetime_edge_cases_and_imports() -> None:
    path_spec = parse_type_annotation(ast.parse("Path", mode="eval").body)
    path_cases = edge_cases_for_type(path_spec)
    path_exprs = [c.expr for c in path_cases]
    assert "Path('')" in path_exprs
    assert "Path('.')" in path_exprs
    assert all("from pathlib import Path" in c.imports for c in path_cases)

    dt_spec = parse_type_annotation(ast.parse("datetime", mode="eval").body)
    dt_cases = edge_cases_for_type(dt_spec)
    dt_exprs = [c.expr for c in dt_cases]
    assert "datetime.min" in dt_exprs
    assert "datetime.max" in dt_exprs
    assert any("timezone.utc" in e for e in dt_exprs)
    assert all("from datetime import datetime, timezone" in c.imports for c in dt_cases)


def test_profiles_scale_case_counts() -> None:
    minimal = _edges("str", BoundaryProfile.MINIMAL)
    standard = _edges("str", BoundaryProfile.STANDARD)
    aggressive = _edges("str", BoundaryProfile.AGGRESSIVE)
    assert len(minimal) < len(standard) < len(aggressive)


def test_ofat_vs_cartesian_and_max_cases_cap(tmp_path: Path) -> None:
    mod_file = tmp_path / "calc.py"
    mod_file.write_text(
        "def compute(a: int, b: float, c: bool) -> float:\n    return a + b\n",
        encoding="utf-8",
    )
    fn = analyze_file(mod_file).functions[0]

    ofat_cases = build_case_matrix(fn, profile=BoundaryProfile.STANDARD, strategy="ofat")
    cart_cases = build_case_matrix(
        fn, profile=BoundaryProfile.STANDARD, strategy="cartesian", max_cases=20
    )

    assert len(ofat_cases) < 25
    assert any(c.case_id == "all_baseline" for c in ofat_cases)
    assert len(cart_cases) == 20
    # All case IDs must be unique
    assert len({c.case_id for c in ofat_cases}) == len(ofat_cases)
    assert len({c.case_id for c in cart_cases}) == len(cart_cases)
