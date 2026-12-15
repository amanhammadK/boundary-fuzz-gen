"""Tests for AST function signature and type-annotation analysis."""

from __future__ import annotations

import ast
from pathlib import Path

from boundary_fuzz_gen.analyzer import (
    analyze_file,
    analyze_path,
    parse_type_annotation,
)


def _parse_type(expr: str):
    node = ast.parse(expr, mode="eval").body
    return parse_type_annotation(node)


def test_parse_primitive_and_stdlib_types() -> None:
    assert _parse_type("int").kind == "int"
    assert _parse_type("float").kind == "float"
    assert _parse_type("str").kind == "str"
    assert _parse_type("bool").kind == "bool"
    assert _parse_type("bytes").kind == "bytes"
    assert _parse_type("None").kind == "none"
    assert _parse_type("Path").kind == "path"
    assert _parse_type("pathlib.Path").kind == "path"
    assert _parse_type("datetime").kind == "datetime"
    assert _parse_type("datetime.datetime").kind == "datetime"
    assert _parse_type("date").kind == "date"


def test_parse_generics_optional_union_literal_and_forward_refs() -> None:
    list_t = _parse_type("list[int]")
    assert list_t.kind == "list"
    assert list_t.args[0].kind == "int"

    dict_t = _parse_type("typing.Dict[str, float]")
    assert dict_t.kind == "dict"
    assert dict_t.args[0].kind == "str"
    assert dict_t.args[1].kind == "float"

    opt_t = _parse_type("Optional[str]")
    assert opt_t.kind == "optional"
    assert opt_t.args[0].kind == "str"

    pep604_opt = _parse_type("int | None")
    assert pep604_opt.kind == "optional"
    assert pep604_opt.args[0].kind == "int"

    lit_t = _parse_type("Literal['fast', 'safe', 0, -1]")
    assert lit_t.kind == "literal"
    assert lit_t.literal_values == ("fast", "safe", 0, -1)

    ann_t = _parse_type("Annotated[Path, 'must exist']")
    assert ann_t.kind == "path"

    fwd_t = _parse_type("'list[Optional[datetime]]'")
    assert fwd_t.kind == "list"
    assert fwd_t.args[0].kind == "optional"
    assert fwd_t.args[0].args[0].kind == "datetime"

    var_tuple = _parse_type("tuple[int, ...]")
    assert var_tuple.kind == "tuple_var"
    assert var_tuple.args[0].kind == "int"


def test_analyze_file_functions_methods_and_visibility(tmp_path: Path) -> None:
    sample = tmp_path / "sample_mod.py"
    sample.write_text(
        """
from pathlib import Path
from typing import Literal, Optional

def public_fn(a: int, /, b: str = "x", *, mode: Literal["a", "b"] = "a") -> Optional[int]:
    return a

async def fetch_item(path: Path) -> str:
    return path.name

def _private_helper(x: int) -> int:
    return x

class Processor:
    def instance_op(self, x: int) -> int:
        return x

    @staticmethod
    def static_op(val: float) -> float:
        return val

    @classmethod
    def from_text(cls, raw: str) -> str:
        return raw

    @property
    def tag(self) -> str:
        return "p"
""",
        encoding="utf-8",
    )

    spec = analyze_file(sample)
    assert spec.parse_error is None
    assert spec.module_name == "sample_mod"

    names = [fn.qualname for fn in spec.functions]
    assert names == ["public_fn", "fetch_item", "Processor.static_op", "Processor.from_text"]

    pub = spec.functions[0]
    assert [p.kind for p in pub.params] == [
        "positional_only",
        "positional_or_keyword",
        "keyword_only",
    ]
    assert pub.return_type is not None and pub.return_type.kind == "optional"

    async_fn = spec.functions[1]
    assert async_fn.is_async is True

    cls_fn = spec.functions[3]
    assert cls_fn.is_classmethod is True
    assert [p.name for p in cls_fn.params] == ["raw"]

    with_private_and_methods = analyze_file(sample, include_private=True, include_methods=True)
    all_names = [fn.qualname for fn in with_private_and_methods.functions]
    assert "_private_helper" in all_names
    assert "Processor.instance_op" in all_names
    assert "Processor.tag" not in all_names


def test_analyze_file_handles_syntax_error_gracefully(tmp_path: Path) -> None:
    broken = tmp_path / "broken.py"
    broken.write_text("def broken(x: int -> str:\n    pass\n", encoding="utf-8")

    spec = analyze_file(broken)
    assert spec.parse_error is not None
    assert "SyntaxError" in spec.parse_error
    assert spec.functions == ()


def test_analyze_path_resolves_package_module_names(tmp_path: Path) -> None:
    pkg = tmp_path / "src" / "my_pkg" / "sub"
    pkg.mkdir(parents=True)
    (tmp_path / "src" / "my_pkg" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "math_ops.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")

    modules = analyze_path(tmp_path / "src" / "my_pkg", src_root=tmp_path / "src")
    mod_names = {m.module_name for m in modules}
    assert "my_pkg.sub.math_ops" in mod_names
