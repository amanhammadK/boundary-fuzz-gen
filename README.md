# boundary-fuzz-gen

Type-annotation-driven `pytest` boundary and edge-case test scaffold generator and static coverage-gap analyzer for Python modules.

`boundary-fuzz-gen` parses Python source files using the standard-library `ast` module (never executing target code during analysis), inspects function signatures and type annotations (`int`, `float`, `str`, `bool`, `bytes`, `list`, `dict`, `set`, `tuple`, `Optional`, `Union`, `Literal`, `Path`, `datetime`, `date`), and emits concrete, runnable `@pytest.mark.parametrize` test suites covering boundary inputs (`0`, `-1`, `NaN`/`inf`, empty strings, Unicode/RTL control sequences, huge payloads, `None`, empty containers, leap-day/min/max timestamps, and path edge cases). It also compares public module APIs against an existing `tests/` directory to report untested functions (`coverage-gaps`).

Zero third-party runtime dependencies. Requires Python 3.10+.

## Architecture

```
+--------------------+     +-------------------+     +-----------------------+
| Python Source Tree | --> | AST Analyzer      | --> | Boundary Synthesizer  |
| (src/, module.py)  |     | (analyzer.py)     |     | (boundaries.py)       |
+--------------------+     | - Signatures      |     | - Type -> EdgeCases   |
                           | - TypeSpec tree   |     | - OFAT / Cartesian    |
                           | - Async / static  |     | - Profiles (min..agg) |
                           +---------+---------+     +-----------+-----------+
                                     |                           |
                                     v                           v
                           +-------------------+     +-----------------------+
                           | Coverage Gap Scan |     | Pytest Code Generator |
                           | (coverage_gaps.py)|     | (generator.py)        |
                           | - AST test index  |     | - Parametrized suites |
                           | - Alias tracking  |     | - Return-type asserts |
                           | - CI exit gates   |     | - Runnable output     |
                           +-------------------+     +-----------------------+
```

## Installation

```bash
pip install git+https://github.com/amanhammadK/boundary-fuzz-gen.git
```

For local development with linting and test dependencies:

```bash
git clone https://github.com/amanhammadK/boundary-fuzz-gen.git
cd boundary-fuzz-gen
pip install -e ".[dev]"
```

## Supported Type Annotations and Synthesized Boundaries

| Annotation | Synthesized Edge Cases (Standard Profile) |
| --- | --- |
| `int` | `0`, `-1`, `1`, `10**18`, `-10**18` (plus int32/int64/100-digit extremes in `aggressive`) |
| `float` | `0.0`, `-0.0`, `-1.0`, `float('nan')`, `float('inf')`, `float('-inf')`, `1e-308`, `1e308` |
| `str` | `''`, whitespace/control chars, Unicode RTL override (`\u202e`), Arabic RTL, `'a' * 10000` |
| `bool` | `False`, `True` |
| `bytes` | `b''`, `b'\x00'`, non-UTF-8 `b'\xff\xfe'`, `b'a' * 10000` |
| `list[T]` / `Sequence[T]` | `[]`, single valid element, inner boundary element, boundary pair, `[elem] * 1000` |
| `dict[K, V]` / `Mapping[K, V]` | `{}`, single baseline entry, boundary key/value entry |
| `set[T]` / `tuple[...]` | `set()`, `()`, single/boundary tuples matching arity |
| `Optional[T]` / `T \| None` | `None` plus all edge cases of `T` |
| `Literal[...]` | Every declared literal value |
| `pathlib.Path` | `Path('')`, `Path('.')`, nonexistent path, `../` traversal, Unicode filename, 200-char path |
| `datetime` / `date` | UTC Unix epoch, naive leap day (`2024-02-29`), `datetime.min`, `datetime.max`, far-future UTC |

Multi-parameter functions default to one-factor-at-a-time (`ofat`) sweeps: each parameter is varied across its full boundary set while sibling parameters stay at valid baseline values, plus an all-minimum corner case. Use `--strategy cartesian` with `--max-cases` when you want full cross-product expansion.

## CLI Usage

### 1. Inspect discovered signatures and planned case counts

```bash
boundary-fuzz-gen inspect src/myapp/pricing.py
```

Sample output:

```text
Module: myapp.pricing (/repo/src/myapp/pricing.py)
  L12   def clamp_discount(rate: float, cap: int = 50) -> float
        status=callable | annotated=True | planned_cases=15
  L24   def normalize_coupon(code: Optional[str], tier: Literal['std', 'vip'] = 'std') -> str
        status=callable | annotated=True | planned_cases=10

Summary: 1 module(s), 2 function(s), 25 planned boundary case(s) [profile=standard, strategy=ofat]
```

### 2. Generate runnable pytest boundary suites

Write tests for a single module to a file, or mirror an entire package directory into `--output-dir`:

```bash
boundary-fuzz-gen generate src/myapp/pricing.py --src-root src -o tests/test_pricing_boundaries.py
boundary-fuzz-gen generate src/myapp --src-root src --output-dir tests/generated --profile aggressive
```

Sample generated pytest output:

```python
"""Auto-generated boundary and edge-case tests for myapp.pricing."""

from __future__ import annotations

import pytest

from myapp.pricing import clamp_discount

ALLOWED_EXCEPTIONS = (
    ValueError,
    TypeError,
    ZeroDivisionError,
    OverflowError,
    KeyError,
    IndexError,
    FileNotFoundError,
    OSError,
)


@pytest.mark.parametrize(
    "rate, cap",
    [
        (1.5, 1),
        (0.0, 1),
        (-1.0, 1),
        (float('nan'), 1),
        (float('inf'), 1),
        (float('-inf'), 1),
        (1.5, 0),
        (1.5, -1),
        (1.5, 10**18),
        (0.0, 0),
    ],
    ids=[
        'all_baseline',
        'rate_zero_f',
        'rate_neg_one_f',
        'rate_nan',
        'rate_pos_inf',
        'rate_neg_inf',
        'cap_zero',
        'cap_neg_one',
        'cap_huge_pos',
        'all_boundary_min',
    ],
)
def test_clamp_discount_boundaries(rate, cap) -> None:
    try:
        _result = clamp_discount(rate, cap)
    except ALLOWED_EXCEPTIONS:
        return
    assert isinstance(_result, (int, float))
```

Pass `--strict` to disable `ALLOWED_EXCEPTIONS` catching and require every boundary input to return without raising.

### 3. Detect untested public functions (`coverage-gaps`)

```bash
boundary-fuzz-gen coverage-gaps src/myapp --tests tests --src-root src --fail-on-gaps
```

Sample output:

```text
Source root : /repo/src/myapp
Tests root  : /repo/tests
Public API  : 14/16 tested (87.5%), 2 untested

Untested public functions:
  - myapp.pricing:normalize_coupon (line 24, typed)
      def normalize_coupon(code: Optional[str], tier: Literal['std', 'vip'] = 'std') -> str
  - myapp.export:write_ledger (line 88, typed)
      def write_ledger(dest: Path, rows: list[dict[str, float]]) -> None
```

Use `--format json` for machine-readable CI integration or `--fail-under 85` to gate pull requests by percentage of tested public functions.

## Subcommand and Flag Reference

| Subcommand | Key Flags | Description |
| --- | --- | --- |
| `generate <target>` | `-o`, `--output-dir`, `--src-root`, `--profile {minimal,standard,aggressive}`, `--strategy {ofat,cartesian}`, `--max-cases N`, `--strict`, `--allow-exceptions LIST`, `--only FUNC`, `--include-private`, `--overwrite`, `--format {code,json}` | Generate runnable `pytest` parametrized boundary test files. |
| `inspect <target>` | `--src-root`, `--profile`, `--strategy`, `--max-cases N`, `--include-private`, `--include-methods`, `--format {text,json}` | Print discovered functions, parsed annotations, and planned test counts. |
| `coverage-gaps <source>` | `--tests DIR`, `--src-root`, `--include-methods`, `--fail-on-gaps`, `--fail-under PCT`, `--format {text,json}` | Statically compare public functions against references in an existing test suite. |

Exit codes:
- `0`: Success (or coverage threshold met).
- `1`: Runtime failure, overwrite refusal, or `--fail-on-gaps` / `--fail-under` threshold violation.
- `2`: Invalid CLI arguments or missing source/tests path.

## Development

```bash
ruff format --check src tests
ruff check src tests
pytest -q
python -m boundary_fuzz_gen --help
```

## License

MIT License. See [LICENSE](LICENSE).
