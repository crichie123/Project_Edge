"""Thin wrapper so the CLI also runs without installing: python scripts/run.py <args>."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from project_edge.cli import main  # noqa: E402

sys.exit(main())
