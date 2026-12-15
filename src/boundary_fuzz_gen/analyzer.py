"""AST-based inspector for Python function signatures and type annotations."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from boundary_fuzz_gen.models import FunctionSpec, ModuleSpec, ParamSpec, TypeSpec

SKIP_DIRS = frozenset(
    {
        "__pycache__",
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        ".tox",
        ".nox",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "build",
        "dist",
        "node_modules",
    }
)

_SIMPLE_TYPE_MAP: dict[str, str] = {
    "int": "int",
    "float": "float",
    "str": "str",
    "bool": "bool",
    "bytes": "bytes",
    "bytearray": "bytes",
    "none": "none",
    "nonetype": "none",
    "list": "list",
    "sequence": "list",
    "mutablesequence": "list",
    "iterable": "list",
    "collection": "list",
    "dict": "dict",
    "mapping": "dict",
    "mutablemapping": "dict",
    "set": "set",
    "frozenset": "set",
    "abstractset": "set",
    "tuple": "tuple",
    "path": "path",
    "purepath": "path",
    "posixpath": "path",
    "windowspath": "path",
    "pathlike": "path",
    "datetime": "datetime",
    "date": "date",
    "any": "any",
    "object": "any",
}


def _extract_name(node: ast.expr) -> str | None:
    """Extract the terminal type identifier from a Name or Attribute node."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _safe_unparse(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _extract_literal_value(node: ast.expr) -> tuple[bool, Any]:
    """Extract a constant value from a Literal[...] argument node."""
    if isinstance(node, ast.Constant):
        return True, node.value
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
        and isinstance(node.operand.value, (int, float))
    ):
        return True, -node.operand.value
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.UAdd)
        and isinstance(node.operand, ast.Constant)
        and isinstance(node.operand.value, (int, float))
    ):
        return True, +node.operand.value
    return False, None


def _flatten_union(items: list[TypeSpec], raw: str) -> TypeSpec:
    """Normalize a Union / PEP 604 `|` type into Optional or Union."""
    flattened: list[TypeSpec] = []
    for item in items:
        if item.kind == "union":
            flattened.extend(item.args)
        elif item.kind == "optional" and item.args:
            flattened.append(item.args[0])
            flattened.append(TypeSpec(kind="none", raw="None"))
        else:
            flattened.append(item)

    has_none = any(t.kind == "none" for t in flattened)
    non_none = [t for t in flattened if t.kind != "none"]

    # Deduplicate by (kind, raw) while preserving order
    deduped: list[TypeSpec] = []
    seen: set[tuple[str, str]] = set()
    for item in non_none:
        key = (item.kind, item.display())
        if key not in seen:
            seen.add(key)
            deduped.append(item)

    if has_none:
        if not deduped:
            return TypeSpec(kind="none", raw=raw or "None")
        if len(deduped) == 1:
            return TypeSpec(kind="optional", args=(deduped[0],), raw=raw)
        inner = TypeSpec(kind="union", args=tuple(deduped), raw=raw)
        return TypeSpec(kind="optional", args=(inner,), raw=raw)

    if len(deduped) == 1:
        return deduped[0]
    return TypeSpec(kind="union", args=tuple(deduped), raw=raw)


def parse_type_annotation(node: ast.expr | None) -> TypeSpec:
    """Parse an AST annotation expression into a normalized TypeSpec."""
    if node is None:
        return TypeSpec(kind="any", raw="Any")

    raw = _safe_unparse(node)

    # String forward reference: e.g. "Optional[int]" or "list[str]"
    if isinstance(node, ast.Constant):
        if node.value is None:
            return TypeSpec(kind="none", raw="None")
        if isinstance(node.value, str):
            text = node.value.strip()
            if not text:
                return TypeSpec(kind="unknown", raw=raw)
            try:
                parsed = ast.parse(text, mode="eval").body
            except SyntaxError:
                return TypeSpec(kind="unknown", raw=text)
            inner = parse_type_annotation(parsed)
            return TypeSpec(
                kind=inner.kind,
                args=inner.args,
                literal_values=inner.literal_values,
                raw=text,
            )
        return TypeSpec(kind="unknown", raw=raw)

    # PEP 604 union syntax: X | Y
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        left = parse_type_annotation(node.left)
        right = parse_type_annotation(node.right)
        return _flatten_union([left, right], raw=raw)

    # Bare Name or Attribute: int, Path, datetime.datetime, typing.Any, etc.
    if isinstance(node, (ast.Name, ast.Attribute)):
        terminal = _extract_name(node)
        if terminal is None:
            return TypeSpec(kind="unknown", raw=raw)
        mapped = _SIMPLE_TYPE_MAP.get(terminal.lower())
        if mapped is not None:
            return TypeSpec(kind=mapped, raw=raw)
        return TypeSpec(kind="unknown", raw=raw)

    # Subscripted generic types: Optional[T], list[T], dict[K, V], Literal[...], Union[...], etc.
    if isinstance(node, ast.Subscript):
        base_name = _extract_name(node.value)
        if base_name is None:
            return TypeSpec(kind="unknown", raw=raw)
        base_lower = base_name.lower()

        slice_node = node.slice
        slice_items = list(slice_node.elts) if isinstance(slice_node, ast.Tuple) else [slice_node]

        if base_lower == "annotated" and slice_items:
            inner = parse_type_annotation(slice_items[0])
            return TypeSpec(
                kind=inner.kind,
                args=inner.args,
                literal_values=inner.literal_values,
                raw=raw,
            )

        if base_lower == "optional":
            inner = parse_type_annotation(slice_items[0]) if slice_items else TypeSpec(kind="any")
            if inner.kind == "optional":
                return inner
            return TypeSpec(kind="optional", args=(inner,), raw=raw)

        if base_lower == "union":
            members = [parse_type_annotation(item) for item in slice_items]
            return _flatten_union(members, raw=raw)

        if base_lower == "literal":
            values: list[Any] = []
            for item in slice_items:
                ok, val = _extract_literal_value(item)
                if ok:
                    values.append(val)
            return TypeSpec(kind="literal", literal_values=tuple(values), raw=raw)

        if base_lower == "tuple":
            if (
                len(slice_items) == 2
                and isinstance(slice_items[1], ast.Constant)
                and slice_items[1].value is Ellipsis
            ):
                elem = parse_type_annotation(slice_items[0])
                return TypeSpec(kind="tuple_var", args=(elem,), raw=raw)
            if (
                len(slice_items) == 1
                and isinstance(slice_items[0], ast.Tuple)
                and not slice_items[0].elts
            ):
                return TypeSpec(kind="tuple", args=(), raw=raw)
            parsed_args = tuple(parse_type_annotation(item) for item in slice_items)
            return TypeSpec(kind="tuple", args=parsed_args, raw=raw)

        mapped = _SIMPLE_TYPE_MAP.get(base_lower)
        if mapped in {"list", "set"}:
            elem = parse_type_annotation(slice_items[0]) if slice_items else TypeSpec(kind="any")
            return TypeSpec(kind=mapped, args=(elem,), raw=raw)
        if mapped == "dict":
            key_t = parse_type_annotation(slice_items[0]) if slice_items else TypeSpec(kind="str")
            val_t = (
                parse_type_annotation(slice_items[1])
                if len(slice_items) > 1
                else TypeSpec(kind="any")
            )
            return TypeSpec(kind="dict", args=(key_t, val_t), raw=raw)
        if mapped == "path":
            return TypeSpec(kind="path", raw=raw)

        return TypeSpec(kind="unknown", raw=raw)

    return TypeSpec(kind="unknown", raw=raw)


def _decorator_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    names: set[str] = set()
    for dec in node.decorator_list:
        if isinstance(dec, ast.Name):
            names.add(dec.id)
        elif isinstance(dec, ast.Attribute):
            names.add(dec.attr)
        elif isinstance(dec, ast.Call):
            if isinstance(dec.func, ast.Name):
                names.add(dec.func.id)
            elif isinstance(dec.func, ast.Attribute):
                names.add(dec.func.attr)
    return names


def _parse_params(
    args: ast.arguments,
    *,
    drop_first_receiver: bool = False,
) -> tuple[ParamSpec, ...]:
    """Convert an AST arguments node into a tuple of ParamSpec entries."""
    result: list[ParamSpec] = []

    positional_all = list(args.posonlyargs) + list(args.args)
    posonly_count = len(args.posonlyargs)
    num_pos = len(positional_all)
    defaults = list(args.defaults)
    default_offset = num_pos - len(defaults)

    for idx, arg in enumerate(positional_all):
        if drop_first_receiver and idx == 0 and arg.arg in {"self", "cls"}:
            continue
        kind = "positional_only" if idx < posonly_count else "positional_or_keyword"
        has_default = idx >= default_offset
        default_node = defaults[idx - default_offset] if has_default else None
        result.append(
            ParamSpec(
                name=arg.arg,
                type_spec=parse_type_annotation(arg.annotation),
                kind=kind,
                has_default=has_default,
                default_repr=_safe_unparse(default_node) if default_node is not None else None,
                is_annotated=arg.annotation is not None,
            )
        )

    if args.vararg is not None:
        result.append(
            ParamSpec(
                name=args.vararg.arg,
                type_spec=parse_type_annotation(args.vararg.annotation),
                kind="var_positional",
                has_default=False,
                is_annotated=args.vararg.annotation is not None,
            )
        )

    for kwarg, kw_default in zip(args.kwonlyargs, args.kw_defaults, strict=False):
        result.append(
            ParamSpec(
                name=kwarg.arg,
                type_spec=parse_type_annotation(kwarg.annotation),
                kind="keyword_only",
                has_default=kw_default is not None,
                default_repr=_safe_unparse(kw_default) if kw_default is not None else None,
                is_annotated=kwarg.annotation is not None,
            )
        )

    if args.kwarg is not None:
        result.append(
            ParamSpec(
                name=args.kwarg.arg,
                type_spec=parse_type_annotation(args.kwarg.annotation),
                kind="var_keyword",
                has_default=False,
                is_annotated=args.kwarg.annotation is not None,
            )
        )

    return tuple(result)


def resolve_module_name(file_path: Path, src_root: Path | None = None) -> str:
    """Infer an importable Python dotted module name for a file path."""
    resolved = file_path.resolve()
    base_root: Path | None = src_root.resolve() if src_root is not None else None

    if base_root is None:
        # Walk upwards while parent directories are Python packages (__init__.py)
        cur = resolved.parent
        package_parts: list[str] = []
        while (cur / "__init__.py").is_file():
            package_parts.append(cur.name)
            cur = cur.parent
        if package_parts:
            package_parts.reverse()
            if resolved.stem == "__init__":
                return ".".join(package_parts)
            return ".".join([*package_parts, resolved.stem])
        return resolved.stem

    try:
        rel = resolved.relative_to(base_root)
    except ValueError:
        return resolved.stem

    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else resolved.stem


def _build_function_spec(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    module_name: str,
    module_path: Path,
    class_name: str | None = None,
) -> FunctionSpec:
    decs = _decorator_names(node)
    is_static = "staticmethod" in decs
    is_classmethod = "classmethod" in decs
    is_property = "property" in decs
    is_method = class_name is not None
    drop_receiver = is_method and not is_static

    qualname = f"{class_name}.{node.name}" if class_name else node.name
    is_public = not node.name.startswith("_") and (
        class_name is None or not class_name.startswith("_")
    )

    return FunctionSpec(
        name=node.name,
        qualname=qualname,
        module_name=module_name,
        module_path=module_path,
        lineno=node.lineno,
        end_lineno=getattr(node, "end_lineno", node.lineno) or node.lineno,
        params=_parse_params(node.args, drop_first_receiver=drop_receiver),
        return_type=parse_type_annotation(node.returns) if node.returns is not None else None,
        class_name=class_name,
        is_method=is_method,
        is_static=is_static,
        is_classmethod=is_classmethod,
        is_property=is_property,
        is_async=isinstance(node, ast.AsyncFunctionDef),
        is_public=is_public,
        docstring=ast.get_docstring(node),
    )


def analyze_file(
    file_path: str | Path,
    *,
    src_root: str | Path | None = None,
    include_private: bool = False,
    include_methods: bool = False,
) -> ModuleSpec:
    """Parse a single Python file and extract its functions and type annotations."""
    path = Path(file_path).resolve()
    root_path = Path(src_root).resolve() if src_root is not None else None
    module_name = resolve_module_name(path, root_path)

    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        return ModuleSpec(
            file_path=path,
            module_name=module_name,
            parse_error=f"IOError: {exc}",
        )

    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        return ModuleSpec(
            file_path=path,
            module_name=module_name,
            parse_error=f"SyntaxError at line {exc.lineno}: {exc.msg}",
        )

    functions: list[FunctionSpec] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            spec = _build_function_spec(
                node,
                module_name=module_name,
                module_path=path,
            )
            if include_private or spec.is_public:
                functions.append(spec)
        elif isinstance(node, ast.ClassDef):
            if not include_private and node.name.startswith("_"):
                continue
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    spec = _build_function_spec(
                        item,
                        module_name=module_name,
                        module_path=path,
                        class_name=node.name,
                    )
                    if spec.is_property:
                        continue
                    if not include_private and not spec.is_public:
                        continue
                    if not include_methods and not spec.is_directly_callable:
                        continue
                    functions.append(spec)

    return ModuleSpec(
        file_path=path,
        module_name=module_name,
        functions=tuple(functions),
    )


def discover_python_files(target: str | Path, *, exclude_tests: bool = False) -> list[Path]:
    """Recursively find Python source files under a file or directory."""
    path = Path(target).resolve()
    if path.is_file():
        return [path] if path.suffix == ".py" else []
    if not path.is_dir():
        return []

    files: list[Path] = []
    for item in sorted(path.rglob("*.py")):
        rel_parts = item.relative_to(path).parts
        if any(part in SKIP_DIRS for part in rel_parts[:-1]):
            continue
        if exclude_tests and (
            item.name.startswith("test_")
            or item.name.endswith("_test.py")
            or item.name == "conftest.py"
            or "tests" in rel_parts[:-1]
        ):
            continue
        files.append(item)
    return files


def analyze_path(
    target: str | Path,
    *,
    src_root: str | Path | None = None,
    include_private: bool = False,
    include_methods: bool = False,
    exclude_tests: bool = False,
) -> list[ModuleSpec]:
    """Analyze a single Python file or a directory of Python files."""
    path = Path(target).resolve()
    effective_root: Path | None
    if src_root is not None:
        effective_root = Path(src_root).resolve()
    elif path.is_dir():
        # If target itself is a package (has __init__.py), its parent is the import root
        effective_root = path.parent if (path / "__init__.py").is_file() else path
    else:
        effective_root = None

    files = discover_python_files(path, exclude_tests=exclude_tests)
    return [
        analyze_file(
            py_file,
            src_root=effective_root,
            include_private=include_private,
            include_methods=include_methods,
        )
        for py_file in files
    ]
