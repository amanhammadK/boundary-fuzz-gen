"""Tests for the boundary-fuzz-gen CLI subcommands, outputs, and exit codes."""

from __future__ import annotations

import json
from pathlib import Path

from boundary_fuzz_gen.cli import main


def test_cli_inspect_text_and_json(tmp_path: Path, capsys) -> None:
    mod = tmp_path / "ops.py"
    mod.write_text("def scale(x: float, factor: int = 2) -> float:\n    return x * factor\n")

    rc = main(["inspect", str(mod)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "def scale(x: float, factor: int = 2) -> float" in out
    assert "Summary:" in out

    rc_json = main(["inspect", str(mod), "--format", "json", "--profile", "minimal"])
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["profile"] == "minimal"
    assert payload["modules"][0]["functions"][0]["name"] == "scale"
    assert payload["modules"][0]["functions"][0]["planned_cases"] >= 1


def test_cli_generate_stdout_file_and_dir(tmp_path: Path, capsys) -> None:
    mod = tmp_path / "strings.py"
    mod.write_text(
        "def slugify(text: str) -> str:\n    return text.strip().lower()\n\n"
        "def reverse(text: str) -> str:\n    return text[::-1]\n",
        encoding="utf-8",
    )

    # Stdout with --only filter
    rc = main(["generate", str(mod), "--only", "slugify", "--profile", "minimal"])
    assert rc == 0
    code = capsys.readouterr().out
    assert "test_slugify_boundaries" in code
    assert "test_reverse_boundaries" not in code

    # Write to single file with JSON summary
    out_file = tmp_path / "test_strings_out.py"
    rc_out = main(["generate", str(mod), "-o", str(out_file), "--format", "json"])
    assert rc_out == 0
    meta = json.loads(capsys.readouterr().out)
    assert meta["modules_generated"] == 1
    assert out_file.is_file()

    # Refuses overwrite without --overwrite
    rc_dup = main(["generate", str(mod), "-o", str(out_file)])
    assert rc_dup == 1
    assert "refusing to overwrite" in capsys.readouterr().err.lower()

    # Output directory mode
    out_dir = tmp_path / "gen_dir"
    rc_dir = main(["generate", str(mod), "--output-dir", str(out_dir)])
    assert rc_dir == 0
    assert (out_dir / "test_strings_boundaries.py").is_file()


def test_cli_coverage_gaps_and_ci_gates(tmp_path: Path, capsys) -> None:
    src = tmp_path / "pkg"
    src.mkdir()
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "core.py").write_text(
        "def covered(x: int) -> int:\n    return x\n\n"
        "def uncovered(y: str) -> int:\n    return len(y)\n",
        encoding="utf-8",
    )

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_core.py").write_text(
        "from pkg.core import covered\n\ndef test_c() -> None:\n    assert covered(1) == 1\n",
        encoding="utf-8",
    )

    # Default exits 0 even with gaps
    rc_ok = main(["coverage-gaps", str(src), "--tests", str(tests_dir)])
    assert rc_ok == 0
    txt = capsys.readouterr().out
    assert "1/2 tested (50.0%), 1 untested" in txt
    assert "uncovered" in txt

    # --fail-on-gaps exits 1
    rc_fail = main(
        ["coverage-gaps", str(src), "--tests", str(tests_dir), "--fail-on-gaps", "--format", "json"]
    )
    assert rc_fail == 1
    data = json.loads(capsys.readouterr().out)
    assert data["untested_count"] == 1
    assert data["gaps"][0]["qualname"] == "uncovered"

    # --fail-under 80 exits 1; --fail-under 40 exits 0
    assert main(["coverage-gaps", str(src), "--tests", str(tests_dir), "--fail-under", "80"]) == 1
    capsys.readouterr()
    assert main(["coverage-gaps", str(src), "--tests", str(tests_dir), "--fail-under", "40"]) == 0
    capsys.readouterr()


def test_cli_error_exit_codes(tmp_path: Path, capsys) -> None:
    missing = tmp_path / "does_not_exist.py"
    assert main(["inspect", str(missing)]) == 2
    assert "does not exist" in capsys.readouterr().err

    assert main(["generate", str(missing)]) == 2
    assert "does not exist" in capsys.readouterr().err

    existing = tmp_path / "empty.py"
    existing.write_text("x = 1\n", encoding="utf-8")
    assert main(["generate", str(existing), "-o", "a.py", "--output-dir", "b"]) == 2
    assert "not both" in capsys.readouterr().err

    assert main(["generate", str(existing), "--max-cases", "0"]) == 2
    assert "at least 1" in capsys.readouterr().err

    assert main(["coverage-gaps", str(existing), "--tests", str(missing)]) == 2
    assert "does not exist" in capsys.readouterr().err
