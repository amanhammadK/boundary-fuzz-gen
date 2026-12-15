"""Data models for AST signature analysis, boundary values, and coverage gaps."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class TypeSpec:
    """Normalized representation of a Python type annotation."""

    kind: str
    args: tuple[TypeSpec, ...] = ()
    literal_values: tuple[Any, ...] = ()
    raw: str = ""

    def display(self) -> str:
        """Return a readable string representation of the type."""
        if self.raw:
            return self.raw
        if self.kind == "literal":
            vals = ", ".join(repr(v) for v in self.literal_values)
            return f"Literal[{vals}]"
        if self.kind == "optional" and self.args:
            return f"Optional[{self.args[0].display()}]"
        if self.kind == "union" and self.args:
            return " | ".join(arg.display() for arg in self.args)
        if self.args:
            inner = ", ".join(arg.display() for arg in self.args)
            return f"{self.kind}[{inner}]"
        return self.kind

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "kind": self.kind,
            "raw": self.display(),
            "args": [arg.to_dict() for arg in self.args],
            "literal_values": [repr(v) for v in self.literal_values],
        }


@dataclass(frozen=True)
class ParamSpec:
    """Metadata for a single function parameter."""

    name: str
    type_spec: TypeSpec
    kind: str = "positional_or_keyword"
    has_default: bool = False
    default_repr: str | None = None
    is_annotated: bool = False

    def format_signature(self) -> str:
        """Format this parameter for human-readable signature display."""
        prefix = ""
        if self.kind == "var_positional":
            prefix = "*"
        elif self.kind == "var_keyword":
            prefix = "**"
        text = f"{prefix}{self.name}"
        if self.is_annotated:
            text += f": {self.type_spec.display()}"
        if self.has_default and self.default_repr is not None:
            text += f" = {self.default_repr}"
        return text

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "kind": self.kind,
            "is_annotated": self.is_annotated,
            "has_default": self.has_default,
            "default_repr": self.default_repr,
            "type": self.type_spec.to_dict(),
        }


@dataclass(frozen=True)
class FunctionSpec:
    """Discovered Python function or method signature."""

    name: str
    qualname: str
    module_name: str
    module_path: Path
    lineno: int
    end_lineno: int
    params: tuple[ParamSpec, ...] = ()
    return_type: TypeSpec | None = None
    class_name: str | None = None
    is_method: bool = False
    is_static: bool = False
    is_classmethod: bool = False
    is_property: bool = False
    is_async: bool = False
    is_public: bool = True
    docstring: str | None = None

    @property
    def has_annotations(self) -> bool:
        """Return True if at least one parameter or the return type is annotated."""
        return any(p.is_annotated for p in self.params) or self.return_type is not None

    @property
    def is_directly_callable(self) -> bool:
        """Return True if callable without instantiating a class."""
        if not self.is_method:
            return True
        return self.is_static or self.is_classmethod

    def format_signature(self) -> str:
        """Return a readable signature string."""
        prefix = "async def " if self.is_async else "def "
        params_str = ", ".join(p.format_signature() for p in self.params)
        ret = f" -> {self.return_type.display()}" if self.return_type is not None else ""
        return f"{prefix}{self.qualname}({params_str}){ret}"

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "qualname": self.qualname,
            "module_name": self.module_name,
            "module_path": str(self.module_path),
            "lineno": self.lineno,
            "end_lineno": self.end_lineno,
            "class_name": self.class_name,
            "is_method": self.is_method,
            "is_static": self.is_static,
            "is_classmethod": self.is_classmethod,
            "is_async": self.is_async,
            "is_public": self.is_public,
            "signature": self.format_signature(),
            "params": [p.to_dict() for p in self.params],
            "return_type": self.return_type.to_dict() if self.return_type else None,
        }


@dataclass(frozen=True)
class ModuleSpec:
    """Analysis result for a single Python source file."""

    file_path: Path
    module_name: str
    functions: tuple[FunctionSpec, ...] = ()
    parse_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "file_path": str(self.file_path),
            "module_name": self.module_name,
            "parse_error": self.parse_error,
            "functions": [f.to_dict() for f in self.functions],
        }


@dataclass(frozen=True)
class EdgeCase:
    """Single concrete boundary or edge-case expression for a parameter."""

    case_id: str
    expr: str
    category: str
    imports: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParameterizedCase:
    """One full argument vector for a generated pytest parametrize entry."""

    case_id: str
    values: tuple[str, ...]
    imports: tuple[str, ...] = ()


@dataclass(frozen=True)
class GeneratedModuleTests:
    """Generated pytest source and metadata for one Python module."""

    module_name: str
    source_path: Path
    suggested_test_filename: str
    code: str
    functions_generated: tuple[str, ...] = ()
    functions_skipped: tuple[str, ...] = ()
    total_cases: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize metadata to a JSON-compatible dictionary."""
        return {
            "module_name": self.module_name,
            "source_path": str(self.source_path),
            "suggested_test_filename": self.suggested_test_filename,
            "functions_generated": list(self.functions_generated),
            "functions_skipped": list(self.functions_skipped),
            "total_cases": self.total_cases,
        }


@dataclass(frozen=True)
class CoverageGap:
    """An untested public function discovered during coverage-gap analysis."""

    module_name: str
    file_path: str
    qualname: str
    lineno: int
    signature: str
    param_count: int
    has_annotations: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "module_name": self.module_name,
            "file_path": self.file_path,
            "qualname": self.qualname,
            "lineno": self.lineno,
            "signature": self.signature,
            "param_count": self.param_count,
            "has_annotations": self.has_annotations,
        }


@dataclass(frozen=True)
class CoverageGapReport:
    """Aggregated static coverage-gap report comparing source modules against tests."""

    source_root: str
    tests_root: str
    total_public: int
    tested_count: int
    untested_count: int
    coverage_ratio: float
    gaps: tuple[CoverageGap, ...] = ()
    tested_symbols: tuple[str, ...] = ()
    parse_errors: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "source_root": self.source_root,
            "tests_root": self.tests_root,
            "total_public": self.total_public,
            "tested_count": self.tested_count,
            "untested_count": self.untested_count,
            "coverage_ratio": round(self.coverage_ratio, 4),
            "gaps": [g.to_dict() for g in self.gaps],
            "tested_symbols": list(self.tested_symbols),
            "parse_errors": list(self.parse_errors),
        }
