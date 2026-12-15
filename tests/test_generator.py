"""Tests for pytest code generation and end-to-end execution of generated suites."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from boundary_fuzz_gen.analyzer import analyze_file
from boundary_fuzz_gen.boundaries import BoundaryProfile
from boundary_fuzz_gen.generator import (
    GeneratorConfig,
    generate_tests_for_module,
    write_generated_tests,
)


def test_generate_and_execute_runnable_pytest_suite(tmp_path: Path) -> None:
    """End-to-end: generate a pytest suite for a real module and run pytest on it."""
    pkg_dir = tmp_path / "demo_pkg"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")

    target_mod = pkg_dir / "validators.py"
    target_mod.write_text(
        """
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional


def clamp_score(value: int, upper: int = 100) -> int:
    if upper < 0:
        raise ValueError("upper must be non-negative")
    return max(0, min(value, upper))


def safe_ratio(num: float, den: float) -> float:
    return num / den


def normalize_tag(text: Optional[str], mode: Literal["lower", "upper"] = "lower") -> str:
    if text is None:
        return ""
    cleaned = text.strip()
    return cleaned.lower() if mode == "lower" else cleaned.upper()


def summarize_items(items: list[int], weights: dict[str, float]) -> int:
    return len(items) + len(weights)


def inspect_path(tmp_path: Path, *, created_at: datetime) -> str:
    return f"{tmp_path.name}:{created_at.year}"


async def async_echo(flag: bool) -> bool:
    return not flag


class Formatter:
    @staticmethod
    def label(code: int) -> str:
        return f"CODE-{code}"
""",
        encoding="utf-8",
    )

    spec = analyze_file(target_mod, src_root=tmp_path)
    generated = generate_tests_for_module(
        spec,
        GeneratorConfig(profile=BoundaryProfile.MINIMAL),
    )

    assert generated.total_cases >= 15
    assert "clamp_score" in generated.functions_generated
    assert "safe_ratio" in generated.functions_generated
    assert "inspect_path" in generated.functions_generated
    assert "async_echo" in generated.functions_generated
    assert "Formatter.label" in generated.functions_generated
    # Fixture collision protection: `tmp_path` renamed to `arg_tmp_path`
    assert "arg_tmp_path" in generated.code
    assert "asyncio.run(" in generated.code
    ast.parse(generated.code)

    out_dir = tmp_path / "generated_tests"
    written = write_generated_tests([generated], out_dir, overwrite=True)
    assert len(written) == 1

    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{tmp_path}{os.pathsep}{existing}" if existing else str(tmp_path)

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", str(written[0])],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Generated pytest failed:\n{proc.stdout}\n{proc.stderr}"
    assert "passed" in proc.stdout


def test_strict_mode_flags_failing_boundary(tmp_path: Path) -> None:
    target = tmp_path / "strict_mod.py"
    target.write_text(
        "def inverse(x: int) -> float:\n    return 1.0 / x\n",
        encoding="utf-8",
    )
    spec = analyze_file(target, src_root=tmp_path)
    generated = generate_tests_for_module(
        spec,
        GeneratorConfig(profile=BoundaryProfile.MINIMAL, strict=True),
    )
    assert "ALLOWED_EXCEPTIONS" not in generated.code

    test_file = tmp_path / generated.suggested_test_filename
    test_file.write_text(generated.code, encoding="utf-8")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(tmp_path)
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", str(test_file)],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    # Must fail on x=0 with ZeroDivisionError in strict mode
    assert proc.returncode == 1
    assert "ZeroDivisionError" in proc.stdout


def test_non_identifier_filename_uses_importlib_loader(tmp_path: Path) -> None:
    script = tmp_path / "my-script.py"
    script.write_text("def double(n: int) -> int:\n    return n * 2\n", encoding="utf-8")

    spec = analyze_file(script)
    generated = generate_tests_for_module(spec, GeneratorConfig(profile=BoundaryProfile.MINIMAL))
    assert "importlib.util.spec_from_file_location" in generated.code
    ast.parse(generated.code)


def test_write_generated_tests_refuses_overwrite_by_default(tmp_path: Path) -> None:
    target = tmp_path / "mod.py"
    target.write_text("def ping() -> bool:\n    return True\n", encoding="utf-8")
    generated = generate_tests_for_module(analyze_file(target))

    out_dir = tmp_path / "tests_out"
    write_generated_tests([generated], out_dir, overwrite=False)
    with pytest.raises(FileExistsError):
        write_generated_tests([generated], out_dir, overwrite=False)
    # With overwrite=True it succeeds
    written = write_generated_tests([generated], out_dir, overwrite=True)
    assert len(written) == 1
