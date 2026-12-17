"""Check this checkout's Python dependencies before starting Streamlit."""

from __future__ import annotations

import argparse
import importlib
from importlib import metadata
import logging
from pathlib import Path
import shlex
import shutil
import sys
import tomllib

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[2]
IMPORTS = {"biopython": "Bio.Align", "rapidfuzz": "rapidfuzz.distance.Levenshtein"}
LOG = logging.getLogger(__name__)


def check_runtime(*, root: Path, strict: bool) -> bool:
    """Check dependency versions and importability with the launching interpreter.

    Args:
        root: Application source directory with its pyproject.toml.
        strict: Require the fast engine and spreadsheet reader during installation.

    Returns:
        True if the runtime can launch under the selected policy.
    """
    requirements = tomllib.loads((root / "pyproject.toml").read_text())["project"]["dependencies"]
    ready = True
    problems = []
    for raw in requirements:
        req = Requirement(raw)
        try:
            version = metadata.version(req.name)
            if not req.specifier.contains(version):
                raise ImportError(f"found {version}")
            importlib.import_module(IMPORTS.get(req.name, req.name))
        except (ImportError, OSError, ValueError, metadata.PackageNotFoundError) as exc:
            soft = req.name in {"rapidfuzz", "openpyxl"} and not strict
            problems.append(raw)
            if not soft:
                ready = False
            LOG.log(logging.WARNING if soft else logging.ERROR, "%s (%s)", raw, exc)
    if problems:
        LOG.warning(
            "Repair this environment with %s",
            shlex.join([sys.executable, "-m", "pip", "install", "--editable", str(root)]),
        )
    if not shutil.which("mafft"):
        LOG.warning("MAFFT unavailable. Aligned identity requires mafft on PATH.")
    return ready


def main(*, argv: list[str] | None = None) -> int:
    """Report the actual interpreter and check the dependency contract."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    LOG.info("E3 Python %s at %s", sys.version.split()[0], sys.executable)
    return 0 if check_runtime(root=ROOT, strict=args.strict) else 2


if __name__ == "__main__":
    raise SystemExit(main())
