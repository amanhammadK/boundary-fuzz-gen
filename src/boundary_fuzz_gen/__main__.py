"""Allow running the CLI via `python -m boundary_fuzz_gen`."""

from __future__ import annotations

from boundary_fuzz_gen.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
