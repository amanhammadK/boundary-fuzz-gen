"""Tests for static AST coverage-gap detection against existing tests/ directories."""

from __future__ import annotations

from pathlib import Path

from boundary_fuzz_gen.coverage_gaps import find_coverage_gaps


def test_detects_tested_and_untested_public_functions(tmp_path: Path) -> None:
    src = tmp_path / "src" / "acme"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "engine.py").write_text(
        """
def parse_record(raw: str) -> dict[str, str]:
    return {"raw": raw}

def compute_checksum(data: bytes) -> int:
    return len(data)

def forgotten_export(x: int) -> int:
    return x * 2

def _internal_only(x: int) -> int:
    return x

class Codec:
    @staticmethod
    def encode_tag(name: str) -> str:
        return name.upper()

    @staticmethod
    def decode_tag(tag: str) -> str:
        return tag.lower()
""",
        encoding="utf-8",
    )

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_engine.py").write_text(
        """
from acme.engine import Codec, compute_checksum as checksum, parse_record, forgotten_export


def test_parse_and_checksum() -> None:
    assert parse_record("a") == {"raw": "a"}
    assert checksum(b"abc") == 3
    assert Codec.encode_tag("ok") == "OK"
""",
        encoding="utf-8",
    )

    report = find_coverage_gaps(src, tests_dir, src_root=tmp_path / "src")

    # Public functions/staticmethods: parse_record, compute_checksum, forgotten_export,
    # Codec.encode_tag, Codec.decode_tag (5 total; _internal_only excluded)
    assert report.total_public == 5
    assert report.tested_count == 3
    assert report.untested_count == 2

    gap_names = {g.qualname for g in report.gaps}
    # forgotten_export was imported but NEVER called or referenced -> still a gap!
    assert gap_names == {"forgotten_export", "Codec.decode_tag"}


def test_disambiguates_same_function_name_across_modules(tmp_path: Path) -> None:
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "alpha.py").write_text("def run(x: int) -> int:\n    return x\n", encoding="utf-8")
    (src / "beta.py").write_text("def run(x: int) -> int:\n    return x + 1\n", encoding="utf-8")

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_alpha.py").write_text(
        "from pkg.alpha import run\n\ndef test_alpha_run() -> None:\n    assert run(1) == 1\n",
        encoding="utf-8",
    )

    report = find_coverage_gaps(src, tests_dir, src_root=tmp_path / "src")
    assert report.total_public == 2
    assert report.tested_count == 1
    assert report.untested_count == 1
    assert report.gaps[0].module_name == "pkg.beta"
    assert report.gaps[0].qualname == "run"


def test_module_import_and_patch_references_count_as_tested(tmp_path: Path) -> None:
    src = tmp_path / "src" / "svc"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "api.py").write_text(
        "def fetch(url: str) -> str:\n    return url\n\ndef retry(n: int) -> int:\n    return n\n",
        encoding="utf-8",
    )

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_api.py").write_text(
        """
import svc.api as api_mod
from unittest.mock import patch


def test_api_helpers() -> None:
    assert api_mod.fetch("https://example.com") == "https://example.com"
    with patch("svc.api.retry") as mocked:
        mocked(3)
""",
        encoding="utf-8",
    )

    report = find_coverage_gaps(src, tests_dir, src_root=tmp_path / "src")
    assert report.total_public == 2
    assert report.tested_count == 2
    assert report.untested_count == 0
    assert report.coverage_ratio == 1.0


def test_coverage_gaps_handles_malformed_test_file(tmp_path: Path) -> None:
    src = tmp_path / "mod.py"
    src.write_text("def healthy(x: int) -> int:\n    return x\n", encoding="utf-8")

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_broken.py").write_text("def test_bad(:\n    pass\n", encoding="utf-8")

    report = find_coverage_gaps(src, tests_dir)
    assert report.untested_count == 1
    assert len(report.parse_errors) == 1
