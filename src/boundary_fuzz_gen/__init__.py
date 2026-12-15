"""Type-annotation-driven pytest boundary and edge-case test scaffold generator."""

from __future__ import annotations

__version__ = "0.1.0"

from boundary_fuzz_gen.analyzer import analyze_file, analyze_path, parse_type_annotation
from boundary_fuzz_gen.boundaries import BoundaryProfile, build_case_matrix, edge_cases_for_type
from boundary_fuzz_gen.coverage_gaps import find_coverage_gaps
from boundary_fuzz_gen.generator import (
    GeneratorConfig,
    generate_tests_for_module,
    write_generated_tests,
)
from boundary_fuzz_gen.models import (
    CoverageGap,
    CoverageGapReport,
    EdgeCase,
    FunctionSpec,
    GeneratedModuleTests,
    ModuleSpec,
    ParameterizedCase,
    ParamSpec,
    TypeSpec,
)

__all__ = [
    "__version__",
    "BoundaryProfile",
    "CoverageGap",
    "CoverageGapReport",
    "EdgeCase",
    "FunctionSpec",
    "GeneratedModuleTests",
    "GeneratorConfig",
    "ModuleSpec",
    "ParamSpec",
    "ParameterizedCase",
    "TypeSpec",
    "analyze_file",
    "analyze_path",
    "build_case_matrix",
    "edge_cases_for_type",
    "find_coverage_gaps",
    "generate_tests_for_module",
    "parse_type_annotation",
    "write_generated_tests",
]
