"""Deterministic boundary and edge-case value synthesis from TypeSpec definitions."""

from __future__ import annotations

import itertools
import re
from enum import Enum

from boundary_fuzz_gen.models import EdgeCase, FunctionSpec, ParameterizedCase, ParamSpec, TypeSpec


class BoundaryProfile(str, Enum):
    """Controls the breadth and extremity of synthesized boundary values."""

    MINIMAL = "minimal"
    STANDARD = "standard"
    AGGRESSIVE = "aggressive"


_VALID_ID_RE = re.compile(r"[^0-9a-zA-Z_]+")


def _slug(text: str) -> str:
    cleaned = _VALID_ID_RE.sub("_", text).strip("_")
    return cleaned[:32] or "case"


def _dedupe_cases(cases: list[EdgeCase]) -> list[EdgeCase]:
    seen_expr: set[str] = set()
    seen_ids: dict[str, int] = {}
    out: list[EdgeCase] = []
    for case in cases:
        if case.expr in seen_expr:
            continue
        seen_expr.add(case.expr)
        cid = case.case_id
        if cid in seen_ids:
            seen_ids[cid] += 1
            cid = f"{cid}_{seen_ids[cid]}"
        else:
            seen_ids[cid] = 1
        out.append(
            EdgeCase(
                case_id=cid,
                expr=case.expr,
                category=case.category,
                imports=case.imports,
            )
        )
    return out


def baseline_case(type_spec: TypeSpec, depth: int = 0) -> EdgeCase:
    """Return a clean, valid representative baseline value for a given type."""
    kind = type_spec.kind

    if kind == "int":
        return EdgeCase("int_valid", "1", "baseline")
    if kind == "float":
        return EdgeCase("float_valid", "1.5", "baseline")
    if kind == "str":
        return EdgeCase("str_valid", "'sample'", "baseline")
    if kind == "bool":
        return EdgeCase("bool_true", "True", "baseline")
    if kind == "bytes":
        return EdgeCase("bytes_valid", "b'sample'", "baseline")
    if kind == "none":
        return EdgeCase("none", "None", "null")
    if kind == "path":
        return EdgeCase("path_valid", "Path('sample.txt')", "path", ("from pathlib import Path",))
    if kind == "datetime":
        return EdgeCase(
            "dt_valid",
            "datetime(2024, 1, 15, 12, 0, 0, tzinfo=timezone.utc)",
            "temporal",
            ("from datetime import datetime, timezone",),
        )
    if kind == "date":
        return EdgeCase(
            "date_valid",
            "date(2024, 1, 15)",
            "temporal",
            ("from datetime import date",),
        )
    if kind == "literal":
        if type_spec.literal_values:
            val = type_spec.literal_values[0]
            return EdgeCase(f"lit_{_slug(repr(val))}", repr(val), "literal")
        return EdgeCase("none", "None", "null")
    if kind == "optional":
        if type_spec.args and depth < 3:
            return baseline_case(type_spec.args[0], depth + 1)
        return EdgeCase("none", "None", "null")
    if kind == "union":
        if type_spec.args and depth < 3:
            return baseline_case(type_spec.args[0], depth + 1)
        return EdgeCase("none", "None", "null")
    if kind == "list":
        if depth >= 2 or not type_spec.args:
            return EdgeCase("list_valid", "[1]", "baseline")
        inner = baseline_case(type_spec.args[0], depth + 1)
        return EdgeCase("list_valid", f"[{inner.expr}]", "baseline", inner.imports)
    if kind == "dict":
        if depth >= 2 or len(type_spec.args) < 2:
            return EdgeCase("dict_valid", "{'k': 1}", "baseline")
        k_case = _hashable_baseline(type_spec.args[0], depth + 1)
        v_case = baseline_case(type_spec.args[1], depth + 1)
        imports = tuple(dict.fromkeys([*k_case.imports, *v_case.imports]))
        return EdgeCase("dict_valid", f"{{{k_case.expr}: {v_case.expr}}}", "baseline", imports)
    if kind == "set":
        if depth >= 2 or not type_spec.args:
            return EdgeCase("set_valid", "{1}", "baseline")
        elem = _hashable_baseline(type_spec.args[0], depth + 1)
        return EdgeCase("set_valid", f"{{{elem.expr}}}", "baseline", elem.imports)
    if kind == "tuple_var":
        if depth >= 2 or not type_spec.args:
            return EdgeCase("tuple_valid", "(1,)", "baseline")
        elem = baseline_case(type_spec.args[0], depth + 1)
        return EdgeCase("tuple_valid", f"({elem.expr},)", "baseline", elem.imports)
    if kind == "tuple":
        if not type_spec.args:
            return EdgeCase("tuple_empty", "()", "container")
        elems = [baseline_case(arg, depth + 1) for arg in type_spec.args]
        imports = tuple(dict.fromkeys(imp for e in elems for imp in e.imports))
        if len(elems) == 1:
            return EdgeCase("tuple_valid", f"({elems[0].expr},)", "baseline", imports)
        expr = "(" + ", ".join(e.expr for e in elems) + ")"
        return EdgeCase("tuple_valid", expr, "baseline", imports)

    return EdgeCase("any_valid", "'sample'", "baseline")


def _hashable_baseline(type_spec: TypeSpec, depth: int = 0) -> EdgeCase:
    """Return a hashable baseline suitable for dict keys or set elements."""
    if type_spec.kind in {"list", "dict", "set"}:
        return EdgeCase("key_str", "'key'", "baseline")
    return baseline_case(type_spec, depth)


def edge_cases_for_type(
    type_spec: TypeSpec,
    profile: BoundaryProfile = BoundaryProfile.STANDARD,
    *,
    depth: int = 0,
) -> list[EdgeCase]:
    """Generate concrete edge-case expressions for a normalized TypeSpec."""
    kind = type_spec.kind

    if kind == "int":
        cases = [
            EdgeCase("zero", "0", "zero"),
            EdgeCase("neg_one", "-1", "negative"),
            EdgeCase("one", "1", "baseline"),
            EdgeCase("huge_pos", "10**18", "huge"),
            EdgeCase("huge_neg", "-10**18", "huge"),
        ]
        if profile == BoundaryProfile.MINIMAL:
            return cases[:4]
        if profile == BoundaryProfile.AGGRESSIVE:
            cases.extend(
                [
                    EdgeCase("int32_max", "2**31 - 1", "huge"),
                    EdgeCase("int32_min", "-2**31", "huge"),
                    EdgeCase("int64_max", "2**63 - 1", "huge"),
                    EdgeCase("huge_100digits", "10**100", "huge"),
                ]
            )
        return cases

    if kind == "float":
        cases = [
            EdgeCase("zero_f", "0.0", "zero"),
            EdgeCase("neg_one_f", "-1.0", "negative"),
            EdgeCase("nan", "float('nan')", "special_float"),
            EdgeCase("pos_inf", "float('inf')", "special_float"),
            EdgeCase("neg_inf", "float('-inf')", "special_float"),
        ]
        if profile != BoundaryProfile.MINIMAL:
            cases.extend(
                [
                    EdgeCase("neg_zero_f", "-0.0", "zero"),
                    EdgeCase("tiny_subnormal", "1e-308", "huge"),
                    EdgeCase("huge_f", "1e308", "huge"),
                ]
            )
        if profile == BoundaryProfile.AGGRESSIVE:
            cases.append(EdgeCase("neg_huge_f", "-1e308", "huge"))
        return cases

    if kind == "str":
        cases = [
            EdgeCase("empty_str", "''", "empty"),
            EdgeCase("whitespace_str", "'   \\t\\n'", "empty"),
            EdgeCase("unicode_rtl", "'\\u202eabc\\u202c'", "unicode"),
            EdgeCase(
                "unicode_arabic_rtl", "'\\u0645\\u0631\\u062d\\u0628\\u0627\\u200f'", "unicode"
            ),
            EdgeCase("huge_str", "'a' * 10000", "huge"),
        ]
        if profile == BoundaryProfile.MINIMAL:
            return [cases[0], cases[2], cases[4]]
        if profile == BoundaryProfile.AGGRESSIVE:
            cases.extend(
                [
                    EdgeCase("unicode_combining", "'cafe\\u0301'", "unicode"),
                    EdgeCase("unicode_emoji_zwj", "'\\U0001f680\\u200d\\U0001f525'", "unicode"),
                    EdgeCase("nul_byte_str", "'abc\\x00def'", "unicode"),
                    EdgeCase("huge_str_100k", "'x' * 100000", "huge"),
                ]
            )
        return cases

    if kind == "bool":
        return [
            EdgeCase("bool_false", "False", "boolean"),
            EdgeCase("bool_true", "True", "boolean"),
        ]

    if kind == "bytes":
        cases = [
            EdgeCase("empty_bytes", "b''", "empty"),
            EdgeCase("nul_bytes", "b'\\x00'", "empty"),
            EdgeCase("non_utf8_bytes", "b'\\xff\\xfe'", "unicode"),
            EdgeCase("huge_bytes", "b'a' * 10000", "huge"),
        ]
        return cases[:3] if profile == BoundaryProfile.MINIMAL else cases

    if kind == "none":
        return [EdgeCase("none", "None", "null")]

    if kind == "literal":
        if not type_spec.literal_values:
            return [EdgeCase("none", "None", "null")]
        return _dedupe_cases(
            [
                EdgeCase(f"lit_{_slug(repr(val))}", repr(val), "literal")
                for val in type_spec.literal_values
            ]
        )

    if kind == "path":
        imp = ("from pathlib import Path",)
        cases = [
            EdgeCase("path_empty", "Path('')", "empty", imp),
            EdgeCase("path_dot", "Path('.')", "path", imp),
            EdgeCase("path_missing", "Path('nonexistent_boundary_target.tmp')", "path", imp),
            EdgeCase("path_traversal", "Path('../parent_escape.txt')", "path", imp),
            EdgeCase(
                "path_unicode",
                "Path('file_\\u0645\\u0631\\u062d\\u0628\\u0627.txt')",
                "unicode",
                imp,
            ),
            EdgeCase("path_long", "Path('a' * 200)", "huge", imp),
        ]
        return cases[:3] if profile == BoundaryProfile.MINIMAL else cases

    if kind == "datetime":
        imp = ("from datetime import datetime, timezone",)
        cases = [
            EdgeCase(
                "dt_epoch_utc",
                "datetime(1970, 1, 1, 0, 0, 0, tzinfo=timezone.utc)",
                "temporal",
                imp,
            ),
            EdgeCase("dt_leap_naive", "datetime(2024, 2, 29, 23, 59, 59)", "temporal", imp),
            EdgeCase("dt_min", "datetime.min", "temporal", imp),
            EdgeCase("dt_max", "datetime.max", "temporal", imp),
            EdgeCase(
                "dt_far_future_utc",
                "datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc)",
                "temporal",
                imp,
            ),
        ]
        return cases[:3] if profile == BoundaryProfile.MINIMAL else cases

    if kind == "date":
        imp = ("from datetime import date",)
        cases = [
            EdgeCase("date_epoch", "date(1970, 1, 1)", "temporal", imp),
            EdgeCase("date_leap", "date(2024, 2, 29)", "temporal", imp),
            EdgeCase("date_min", "date.min", "temporal", imp),
            EdgeCase("date_max", "date.max", "temporal", imp),
        ]
        return cases[:3] if profile == BoundaryProfile.MINIMAL else cases

    if kind == "optional":
        out = [EdgeCase("none", "None", "null")]
        if type_spec.args and depth < 3:
            out.extend(edge_cases_for_type(type_spec.args[0], profile, depth=depth + 1))
        return _dedupe_cases(out)

    if kind == "union":
        out = []
        sub_profile = BoundaryProfile.MINIMAL if len(type_spec.args) > 2 else profile
        for member in type_spec.args:
            if depth < 3:
                out.extend(edge_cases_for_type(member, sub_profile, depth=depth + 1))
        return _dedupe_cases(out) if out else [EdgeCase("none", "None", "null")]

    if kind == "list":
        out = [EdgeCase("empty_list", "[]", "container")]
        if depth < 2:
            elem_type = type_spec.args[0] if type_spec.args else TypeSpec(kind="int")
            elem_cases = edge_cases_for_type(elem_type, BoundaryProfile.MINIMAL, depth=depth + 1)
            base_elem = baseline_case(elem_type, depth + 1)
            out.append(
                EdgeCase("single_item_list", f"[{base_elem.expr}]", "container", base_elem.imports)
            )
            if elem_cases:
                e0 = elem_cases[0]
                out.append(
                    EdgeCase(
                        f"list_with_{e0.case_id}",
                        f"[{e0.expr}]",
                        "container",
                        e0.imports,
                    )
                )
            if len(elem_cases) >= 2:
                e0, e1 = elem_cases[0], elem_cases[1]
                imps = tuple(dict.fromkeys([*e0.imports, *e1.imports]))
                out.append(
                    EdgeCase("list_boundary_pair", f"[{e0.expr}, {e1.expr}]", "container", imps)
                )
            if profile != BoundaryProfile.MINIMAL:
                size = 5000 if profile == BoundaryProfile.AGGRESSIVE else 1000
                out.append(
                    EdgeCase(
                        f"huge_list_{size}",
                        f"[{base_elem.expr}] * {size}",
                        "huge",
                        base_elem.imports,
                    )
                )
        return _dedupe_cases(out)

    if kind == "dict":
        out = [EdgeCase("empty_dict", "{}", "container")]
        if depth < 2:
            key_type = type_spec.args[0] if type_spec.args else TypeSpec(kind="str")
            val_type = type_spec.args[1] if len(type_spec.args) > 1 else TypeSpec(kind="int")
            k_base = _hashable_baseline(key_type, depth + 1)
            v_cases = edge_cases_for_type(val_type, BoundaryProfile.MINIMAL, depth=depth + 1)
            v_base = baseline_case(val_type, depth + 1)
            imps = tuple(dict.fromkeys([*k_base.imports, *v_base.imports]))
            out.append(
                EdgeCase(
                    "single_entry_dict", f"{{{k_base.expr}: {v_base.expr}}}", "container", imps
                )
            )
            if v_cases:
                v0 = v_cases[0]
                k_cases = (
                    edge_cases_for_type(key_type, BoundaryProfile.MINIMAL, depth=depth + 1)
                    if key_type.kind not in {"list", "dict", "set"}
                    else [k_base]
                )
                k0 = k_cases[0] if k_cases else k_base
                imps2 = tuple(dict.fromkeys([*k0.imports, *v0.imports]))
                out.append(
                    EdgeCase(
                        "boundary_entry_dict",
                        f"{{{k0.expr}: {v0.expr}}}",
                        "container",
                        imps2,
                    )
                )
        return _dedupe_cases(out)

    if kind == "set":
        out = [EdgeCase("empty_set", "set()", "container")]
        if depth < 2:
            elem_type = type_spec.args[0] if type_spec.args else TypeSpec(kind="int")
            e_base = _hashable_baseline(elem_type, depth + 1)
            out.append(
                EdgeCase("single_item_set", f"{{{e_base.expr}}}", "container", e_base.imports)
            )
        return _dedupe_cases(out)

    if kind == "tuple_var":
        out = [EdgeCase("empty_tuple", "()", "container")]
        if depth < 2:
            elem_type = type_spec.args[0] if type_spec.args else TypeSpec(kind="int")
            e_base = baseline_case(elem_type, depth + 1)
            out.append(EdgeCase("single_tuple", f"({e_base.expr},)", "container", e_base.imports))
        return _dedupe_cases(out)

    if kind == "tuple":
        if not type_spec.args:
            return [EdgeCase("empty_tuple", "()", "container")]
        base_elems = [baseline_case(arg, depth + 1) for arg in type_spec.args]
        base_imps = tuple(dict.fromkeys(imp for e in base_elems for imp in e.imports))
        if len(base_elems) == 1:
            base_expr = f"({base_elems[0].expr},)"
        else:
            base_expr = "(" + ", ".join(e.expr for e in base_elems) + ")"
        out = [EdgeCase("tuple_baseline", base_expr, "container", base_imps)]
        if depth < 2:
            first_edges = edge_cases_for_type(
                type_spec.args[0], BoundaryProfile.MINIMAL, depth=depth + 1
            )
            if first_edges:
                elems = [first_edges[0], *base_elems[1:]]
                imps = tuple(dict.fromkeys(imp for e in elems for imp in e.imports))
                expr = (
                    f"({elems[0].expr},)"
                    if len(elems) == 1
                    else "(" + ", ".join(e.expr for e in elems) + ")"
                )
                out.append(EdgeCase("tuple_boundary", expr, "container", imps))
        return _dedupe_cases(out)

    # Fallback for Any / unannotated / unknown custom types
    fallback = [
        EdgeCase("none", "None", "null"),
        EdgeCase("zero", "0", "zero"),
        EdgeCase("empty_str", "''", "empty"),
        EdgeCase("empty_list", "[]", "container"),
        EdgeCase("empty_dict", "{}", "container"),
    ]
    return fallback[:3] if profile == BoundaryProfile.MINIMAL else fallback


def _selectable_params(func: FunctionSpec) -> list[ParamSpec]:
    """Return parameters that can be bound directly in parametrized test calls."""
    return [p for p in func.params if p.kind not in {"var_positional", "var_keyword"}]


def build_case_matrix(
    func: FunctionSpec,
    *,
    profile: BoundaryProfile = BoundaryProfile.STANDARD,
    strategy: str = "ofat",
    max_cases: int = 64,
) -> list[ParameterizedCase]:
    """Build a bounded matrix of argument vectors for a function's parameters.

    Strategies:
    - ``ofat`` (one-factor-at-a-time): holds other parameters at valid baselines
      while sweeping every boundary value of each parameter, plus an all-first
      extreme corner case. Avoids exponential Cartesian blowup.
    - ``cartesian``: full Cartesian product capped at ``max_cases``.
    """
    params = _selectable_params(func)
    if not params:
        return []

    per_param_edges = [edge_cases_for_type(p.type_spec, profile) for p in params]
    baselines = [baseline_case(p.type_spec) for p in params]

    if len(params) == 1:
        cases = [
            ParameterizedCase(
                case_id=edge.case_id,
                values=(edge.expr,),
                imports=edge.imports,
            )
            for edge in per_param_edges[0][:max_cases]
        ]
        return cases

    raw_cases: list[ParameterizedCase] = []
    seen_vectors: set[tuple[str, ...]] = set()
    seen_ids: dict[str, int] = {}

    def _add(case_id: str, chosen: list[EdgeCase]) -> None:
        if len(raw_cases) >= max_cases:
            return
        vector = tuple(c.expr for c in chosen)
        if vector in seen_vectors:
            return
        seen_vectors.add(vector)
        cid = case_id
        if cid in seen_ids:
            seen_ids[cid] += 1
            cid = f"{cid}_{seen_ids[cid]}"
        else:
            seen_ids[cid] = 1
        imports = tuple(dict.fromkeys(imp for c in chosen for imp in c.imports))
        raw_cases.append(ParameterizedCase(case_id=cid, values=vector, imports=imports))

    if strategy == "cartesian":
        for combo in itertools.product(*per_param_edges):
            if len(raw_cases) >= max_cases:
                break
            cid = "__".join(f"{p.name}_{c.case_id}" for p, c in zip(params, combo, strict=True))
            _add(cid[:72], list(combo))
        return raw_cases

    # Default: OFAT (one-factor-at-a-time) + extreme corner vector
    _add("all_baseline", baselines)

    for idx, param in enumerate(params):
        for edge in per_param_edges[idx]:
            vector = list(baselines)
            vector[idx] = edge
            _add(f"{param.name}_{edge.case_id}", vector)

    all_first = [edges[0] for edges in per_param_edges]
    _add("all_boundary_min", all_first)

    return raw_cases
