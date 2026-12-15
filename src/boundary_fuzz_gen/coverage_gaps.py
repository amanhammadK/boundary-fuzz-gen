"""Static AST coverage-gap detector comparing public functions against a tests directory."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

from boundary_fuzz_gen.analyzer import analyze_path, discover_python_files
from boundary_fuzz_gen.models import CoverageGap, CoverageGapReport, FunctionSpec


@dataclass
class _TestSymbolIndex:
    """Indexed references to symbols observed across test files."""

    qualified_refs: set[tuple[str, str]] = field(default_factory=set)
    class_method_refs: set[tuple[str, str]] = field(default_factory=set)
    bare_refs: set[str] = field(default_factory=set)
    parse_errors: list[str] = field(default_factory=list)


def _resolve_dotted_attr(node: ast.AST) -> list[str] | None:
    """Resolve `a.b.c` into ['a', 'b', 'c'], or None if rooted at a non-Name."""
    parts: list[str] = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        parts.reverse()
        return parts
    return None


def _index_test_file(file_path: Path, index: _TestSymbolIndex) -> None:
    """Parse one test file and record all symbol references made outside import lines."""
    try:
        source = file_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(file_path))
    except (OSError, SyntaxError) as exc:
        index.parse_errors.append(f"{file_path}: {exc}")
        return

    # alias -> (module_name, original_symbol_name)
    imported_symbols: dict[str, tuple[str, str]] = {}
    # alias -> module_name
    imported_modules: dict[str, str] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                if alias.name == "*":
                    continue
                local = alias.asname or alias.name
                imported_symbols[local] = (node.module, alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    imported_modules[alias.asname] = alias.name
                else:
                    root = alias.name.split(".", 1)[0]
                    imported_modules[root] = root
                    imported_modules[alias.name] = alias.name

    def _visit_expr_subtree(root_node: ast.AST) -> None:
        for node in ast.walk(root_node):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                continue

            if isinstance(node, ast.Call):
                # Detect getattr(obj, "func_name")
                if (
                    isinstance(node.func, ast.Name)
                    and node.func.id == "getattr"
                    and len(node.args) >= 2
                    and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)
                ):
                    index.bare_refs.add(node.args[1].value)

                # Detect unittest.mock.patch("pkg.mod.func")
                if (
                    (
                        (isinstance(node.func, ast.Name) and node.func.id == "patch")
                        or (isinstance(node.func, ast.Attribute) and node.func.attr == "patch")
                    )
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                    and "." in node.args[0].value
                ):
                    mod_part, sym_part = node.args[0].value.rsplit(".", 1)
                    index.qualified_refs.add((mod_part, sym_part))

            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                chain = _resolve_dotted_attr(node)
                if chain and len(chain) >= 2:
                    head = chain[0]
                    tail = chain[-1]
                    prefix = ".".join(chain[:-1])
                    if prefix in imported_modules:
                        index.qualified_refs.add((imported_modules[prefix], tail))
                    elif head in imported_modules:
                        resolved_mod = imported_modules[head]
                        if len(chain) == 2:
                            index.qualified_refs.add((resolved_mod, tail))
                        else:
                            sub_mod = ".".join([resolved_mod, *chain[1:-1]])
                            index.qualified_refs.add((sub_mod, tail))
                            index.class_method_refs.add((chain[-2], tail))
                    elif head in imported_symbols:
                        orig_mod, orig_sym = imported_symbols[head]
                        # e.g. from pkg import mod; mod.func() OR from pkg.mod import Cls; Cls.m()
                        index.qualified_refs.add((f"{orig_mod}.{orig_sym}", tail))
                        index.qualified_refs.add((orig_mod, f"{orig_sym}.{tail}"))
                        index.class_method_refs.add((orig_sym, tail))
                    else:
                        # Instance or local variable attribute call (e.g., parser.parse())
                        index.class_method_refs.add((chain[-2], tail))
                        index.bare_refs.add(tail)
                else:
                    index.bare_refs.add(node.attr)

            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                if node.id in imported_symbols:
                    orig_mod, orig_sym = imported_symbols[node.id]
                    index.qualified_refs.add((orig_mod, orig_sym))
                elif node.id not in imported_modules:
                    index.bare_refs.add(node.id)

    for stmt in tree.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            continue
        _visit_expr_subtree(stmt)


def _is_function_tested(func: FunctionSpec, index: _TestSymbolIndex) -> bool:
    """Check whether a discovered FunctionSpec has a matching reference in tests."""
    # Exact (module, qualname) or (module, name) match
    if (func.module_name, func.qualname) in index.qualified_refs:
        return True
    if not func.is_method and (func.module_name, func.name) in index.qualified_refs:
        return True

    # Shortened module suffix match (e.g., `from math_utils import clamp` vs `pkg.math_utils`)
    short_mod = func.module_name.rsplit(".", 1)[-1]
    for ref_mod, ref_sym in index.qualified_refs:
        if ref_sym in {func.qualname, func.name} and (
            ref_mod == func.module_name
            or ref_mod == short_mod
            or func.module_name.endswith(f".{ref_mod}")
            or ref_mod.endswith(f".{func.module_name}")
        ):
            if func.is_method and ref_sym == func.name and func.class_name:
                continue
            return True

    # Class.method match
    if func.class_name and (func.class_name, func.name) in index.class_method_refs:
        return True

    # Fallback: bare reference (e.g., instance method `obj.method()` or dynamic helper)
    return func.name in index.bare_refs


def find_coverage_gaps(
    source_target: str | Path,
    tests_target: str | Path,
    *,
    src_root: str | Path | None = None,
    include_methods: bool = False,
) -> CoverageGapReport:
    """Compare public functions in source_target against test references in tests_target."""
    src_path = Path(source_target).resolve()
    tests_path = Path(tests_target).resolve()

    modules = analyze_path(
        src_path,
        src_root=src_root,
        include_private=False,
        include_methods=include_methods,
        exclude_tests=True,
    )

    parse_errors: list[str] = [
        f"{m.file_path}: {m.parse_error}" for m in modules if m.parse_error is not None
    ]

    public_functions: list[FunctionSpec] = []
    for mod in modules:
        for fn in mod.functions:
            if fn.is_public:
                public_functions.append(fn)

    index = _TestSymbolIndex()
    test_files = discover_python_files(tests_path, exclude_tests=False)
    for test_file in test_files:
        _index_test_file(test_file, index)
    parse_errors.extend(index.parse_errors)

    gaps: list[CoverageGap] = []
    tested_symbols: list[str] = []

    for fn in public_functions:
        fq_symbol = f"{fn.module_name}:{fn.qualname}"
        if _is_function_tested(fn, index):
            tested_symbols.append(fq_symbol)
        else:
            gaps.append(
                CoverageGap(
                    module_name=fn.module_name,
                    file_path=str(fn.module_path),
                    qualname=fn.qualname,
                    lineno=fn.lineno,
                    signature=fn.format_signature(),
                    param_count=len(fn.params),
                    has_annotations=fn.has_annotations,
                )
            )

    total = len(public_functions)
    tested_count = len(tested_symbols)
    untested_count = len(gaps)
    ratio = (tested_count / total) if total > 0 else 1.0

    return CoverageGapReport(
        source_root=str(src_path),
        tests_root=str(tests_path),
        total_public=total,
        tested_count=tested_count,
        untested_count=untested_count,
        coverage_ratio=ratio,
        gaps=tuple(gaps),
        tested_symbols=tuple(tested_symbols),
        parse_errors=tuple(parse_errors),
    )
