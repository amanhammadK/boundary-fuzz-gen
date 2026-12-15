"""Generates runnable pytest parametrized boundary test modules from AST specs."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from boundary_fuzz_gen.boundaries import BoundaryProfile, build_case_matrix
from boundary_fuzz_gen.models import (
    FunctionSpec,
    GeneratedModuleTests,
    ModuleSpec,
    ParamSpec,
    TypeSpec,
)

DEFAULT_ALLOWED_EXCEPTIONS: tuple[str, ...] = (
    "ValueError",
    "TypeError",
    "ZeroDivisionError",
    "OverflowError",
    "KeyError",
    "IndexError",
    "FileNotFoundError",
    "OSError",
)

PYTEST_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "request",
        "tmp_path",
        "tmp_path_factory",
        "tmpdir",
        "tmpdir_factory",
        "monkeypatch",
        "capsys",
        "capfd",
        "capsysbinary",
        "capfdbinary",
        "caplog",
        "recwarn",
        "pytestconfig",
        "cache",
        "doctest_namespace",
        "record_property",
        "record_testsuite_property",
        "record_xml_attribute",
        "pytest",
        "asyncio",
        "Path",
        "datetime",
        "date",
        "timezone",
        "ALLOWED_EXCEPTIONS",
        "_result",
    }
)

_IDENT_RE = re.compile(r"[^0-9a-zA-Z_]+")


@dataclass(frozen=True)
class GeneratorConfig:
    """Configuration for pytest boundary test generation."""

    profile: BoundaryProfile = BoundaryProfile.STANDARD
    strategy: str = "ofat"
    max_cases: int = 64
    strict: bool = False
    allowed_exceptions: tuple[str, ...] = DEFAULT_ALLOWED_EXCEPTIONS
    only_functions: tuple[str, ...] = ()
    include_methods: bool = False


def _sanitize_ident(name: str) -> str:
    cleaned = _IDENT_RE.sub("_", name).strip("_")
    if not cleaned or cleaned[0].isdigit():
        return f"fn_{cleaned}"
    return cleaned


def _is_valid_dotted_module(module_name: str) -> bool:
    if not module_name:
        return False
    return all(part.isidentifier() for part in module_name.split("."))


def _safe_param_var(param_name: str) -> str:
    if param_name in PYTEST_RESERVED_NAMES:
        return f"arg_{param_name}"
    return param_name


def _return_assertion(return_type: TypeSpec | None) -> tuple[str | None, tuple[str, ...]]:
    """Build a safe, accurate runtime type assertion from a return TypeSpec."""
    if return_type is None:
        return None, ()

    kind = return_type.kind
    if kind == "none":
        return "assert _result is None", ()
    if kind == "bool":
        return "assert isinstance(_result, bool)", ()
    if kind == "int":
        return "assert isinstance(_result, int)", ()
    if kind == "float":
        return "assert isinstance(_result, (int, float))", ()
    if kind == "str":
        return "assert isinstance(_result, str)", ()
    if kind == "bytes":
        return "assert isinstance(_result, (bytes, bytearray))", ()
    if kind == "list":
        return "assert isinstance(_result, list)", ()
    if kind == "dict":
        return "assert isinstance(_result, dict)", ()
    if kind == "set":
        return "assert isinstance(_result, (set, frozenset))", ()
    if kind in {"tuple", "tuple_var"}:
        return "assert isinstance(_result, tuple)", ()
    if kind == "path":
        return "assert isinstance(_result, Path)", ("from pathlib import Path",)
    if kind == "datetime":
        return "assert isinstance(_result, datetime)", ("from datetime import datetime",)
    if kind == "date":
        return "assert isinstance(_result, date)", ("from datetime import date",)
    if kind == "literal" and return_type.literal_values:
        vals = ", ".join(repr(v) for v in return_type.literal_values)
        if len(return_type.literal_values) == 1:
            vals += ","
        return f"assert _result in ({vals})", ()
    if kind == "optional" and return_type.args:
        inner_assert, inner_imports = _return_assertion(return_type.args[0])
        if inner_assert and inner_assert.startswith("assert "):
            cond = inner_assert[len("assert ") :]
            return f"assert _result is None or ({cond})", inner_imports
    return None, ()


def _format_call_expression(
    callable_ref: str,
    params: list[ParamSpec],
    param_vars: list[str],
    *,
    is_async: bool,
) -> str:
    """Format the target function invocation respecting positional-only & kw-only params."""
    call_args: list[str] = []
    for param, var_name in zip(params, param_vars, strict=True):
        if param.kind == "keyword_only":
            call_args.append(f"{param.name}={var_name}")
        else:
            call_args.append(var_name)
    raw_call = f"{callable_ref}({', '.join(call_args)})"
    if is_async:
        return f"asyncio.run({raw_call})"
    return raw_call


def _suggested_test_name(module_spec: ModuleSpec) -> str:
    slug = _sanitize_ident(module_spec.module_name.replace(".", "_"))
    return f"test_{slug}_boundaries.py"


def generate_tests_for_module(
    module_spec: ModuleSpec,
    config: GeneratorConfig | None = None,
) -> GeneratedModuleTests:
    """Generate a complete, runnable pytest module for all eligible functions."""
    cfg = config or GeneratorConfig()
    only_set = set(cfg.only_functions)

    selected: list[FunctionSpec] = []
    skipped: list[str] = []

    for func in module_spec.functions:
        if only_set and func.name not in only_set and func.qualname not in only_set:
            continue
        if func.is_method and not func.is_directly_callable:
            if not cfg.include_methods:
                skipped.append(func.qualname)
                continue
            # Instance methods require an instance; skip unless static/classmethod
            skipped.append(func.qualname)
            continue
        selected.append(func)

    extra_imports: list[str] = []
    target_symbols: list[str] = []
    test_blocks: list[str] = []
    generated_names: list[str] = []
    total_cases = 0

    use_direct_import = _is_valid_dotted_module(module_spec.module_name)

    for func in selected:
        params = [p for p in func.params if p.kind not in {"var_positional", "var_keyword"}]
        symbol_to_import = func.class_name if func.class_name else func.name
        if symbol_to_import not in target_symbols:
            target_symbols.append(symbol_to_import)

        callable_ref = func.qualname if use_direct_import else f"_TARGET_MODULE.{func.qualname}"

        if func.is_async:
            extra_imports.append("import asyncio")

        ret_assert, ret_imports = _return_assertion(func.return_type)
        extra_imports.extend(ret_imports)

        test_fn_name = f"test_{_sanitize_ident(func.qualname)}_boundaries"
        generated_names.append(func.qualname)

        if not params:
            # Zero-argument function: generate a direct smoke/contract test
            total_cases += 1
            call_expr = _format_call_expression(callable_ref, [], [], is_async=func.is_async)
            lines = [f"def {test_fn_name}() -> None:"]
            if cfg.strict:
                if ret_assert:
                    lines.append(f"    _result = {call_expr}")
                    lines.append(f"    {ret_assert}")
                else:
                    lines.append(f"    {call_expr}")
            else:
                lines.append("    try:")
                lines.append(f"        _result = {call_expr}")
                lines.append("    except ALLOWED_EXCEPTIONS:")
                lines.append("        return")
                if ret_assert:
                    lines.append(f"    {ret_assert}")
                else:
                    lines.append("    del _result")
            test_blocks.append("\n".join(lines))
            continue

        cases = build_case_matrix(
            func,
            profile=cfg.profile,
            strategy=cfg.strategy,
            max_cases=cfg.max_cases,
        )
        total_cases += len(cases)
        for case in cases:
            extra_imports.extend(case.imports)

        param_vars = [_safe_param_var(p.name) for p in params]
        argnames = ", ".join(param_vars)

        lines = ["@pytest.mark.parametrize("]
        lines.append(f'    "{argnames}",')
        lines.append("    [")
        for case in cases:
            if len(case.values) == 1:
                lines.append(f"        {case.values[0]},")
            else:
                joined = ", ".join(case.values)
                lines.append(f"        ({joined}),")
        lines.append("    ],")
        lines.append("    ids=[")
        for case in cases:
            lines.append(f"        {case.case_id!r},")
        lines.append("    ],")
        lines.append(")")
        lines.append(f"def {test_fn_name}({argnames}) -> None:")

        call_expr = _format_call_expression(
            callable_ref, params, param_vars, is_async=func.is_async
        )
        if cfg.strict:
            if ret_assert:
                lines.append(f"    _result = {call_expr}")
                lines.append(f"    {ret_assert}")
            else:
                lines.append(f"    {call_expr}")
        else:
            lines.append("    try:")
            lines.append(f"        _result = {call_expr}")
            lines.append("    except ALLOWED_EXCEPTIONS:")
            lines.append("        return")
            if ret_assert:
                lines.append(f"    {ret_assert}")
            else:
                lines.append("    del _result")

        test_blocks.append("\n".join(lines))

    # Merge & deduplicate stdlib imports cleanly (merge datetime imports)
    normalized_imports = _merge_imports(extra_imports)

    header_lines = [
        f'"""Auto-generated boundary and edge-case tests for {module_spec.module_name}."""',
        "",
        "from __future__ import annotations",
        "",
    ]

    stdlib_imports: list[str] = []
    if not use_direct_import and selected:
        stdlib_imports.append("import importlib.util")
        stdlib_imports.append("from pathlib import Path")
    for imp in normalized_imports:
        if imp not in stdlib_imports:
            stdlib_imports.append(imp)

    if stdlib_imports:
        header_lines.extend(sorted(stdlib_imports))
        header_lines.append("")

    header_lines.append("import pytest")

    if selected:
        if use_direct_import:
            sorted_syms = ", ".join(sorted(target_symbols))
            header_lines.append("")
            header_lines.append(f"from {module_spec.module_name} import {sorted_syms}")
        else:
            header_lines.extend(
                [
                    "",
                    f"_SPEC = importlib.util.spec_from_file_location("
                    f"{_sanitize_ident(module_spec.module_name)!r}, "
                    f"Path({str(module_spec.file_path)!r}))",
                    "assert _SPEC is not None and _SPEC.loader is not None",
                    "_TARGET_MODULE = importlib.util.module_from_spec(_SPEC)",
                    "_SPEC.loader.exec_module(_TARGET_MODULE)",
                ]
            )

    if not cfg.strict and selected:
        exc_tuple = ", ".join(cfg.allowed_exceptions)
        if len(cfg.allowed_exceptions) == 1:
            exc_tuple += ","
        header_lines.extend(["", f"ALLOWED_EXCEPTIONS = ({exc_tuple})"])

    if not test_blocks:
        header_lines.extend(
            [
                "",
                "",
                "def test_no_eligible_functions() -> None:",
                f"    # No directly callable functions found in {module_spec.module_name}.",
                "    assert True",
                "",
            ]
        )
        code = "\n".join(header_lines)
    else:
        body = "\n\n\n".join(test_blocks)
        code = "\n".join(header_lines) + "\n\n\n" + body + "\n"

    # Validate generated Python syntax before returning
    ast.parse(code)

    return GeneratedModuleTests(
        module_name=module_spec.module_name,
        source_path=module_spec.file_path,
        suggested_test_filename=_suggested_test_name(module_spec),
        code=code,
        functions_generated=tuple(generated_names),
        functions_skipped=tuple(skipped),
        total_cases=total_cases,
    )


def _merge_imports(imports: list[str]) -> list[str]:
    """Deduplicate and merge `from <mod> import ...` statements."""
    bare_imports: list[str] = []
    from_imports: dict[str, set[str]] = {}

    for imp in imports:
        if imp.startswith("from ") and " import " in imp:
            mod_part, names_part = imp[len("from ") :].split(" import ", 1)
            mod = mod_part.strip()
            names = {n.strip() for n in names_part.split(",") if n.strip()}
            from_imports.setdefault(mod, set()).update(names)
        elif imp not in bare_imports:
            bare_imports.append(imp)

    merged = list(sorted(bare_imports))
    for mod in sorted(from_imports):
        names_str = ", ".join(sorted(from_imports[mod]))
        merged.append(f"from {mod} import {names_str}")
    return merged


def write_generated_tests(
    generated: list[GeneratedModuleTests],
    output_dir: str | Path,
    *,
    overwrite: bool = False,
) -> list[Path]:
    """Write generated pytest files into an output directory."""
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for item in generated:
        dest = out_root / item.suggested_test_filename
        if dest.exists() and not overwrite:
            raise FileExistsError(f"Refusing to overwrite existing file: {dest} (use --overwrite)")
        dest.write_text(item.code, encoding="utf-8")
        written.append(dest)
    return written
