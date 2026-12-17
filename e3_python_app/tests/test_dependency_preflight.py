"""Verify install, launch and exact edit distance without RapidFuzz."""

import builtins
from importlib import metadata
import os
import subprocess
import sys
from unittest.mock import patch

import pytest

from e3app import dependencies as deps, hog_medoid as hm


def test_check_detects_versions_and_broken_extensions(tmp_path):
    """Fast-engine failures are recoverable on launch and fatal in strict checks."""
    manifest = tmp_path / "pyproject.toml"
    manifest.write_text('[project]\ndependencies=["rapidfuzz>=3.10,<4"]\n')
    with (
        patch.object(deps.metadata, "version", return_value="3.0"),
        patch.object(deps.shutil, "which", return_value=None),
    ):
        assert deps.check_runtime(root=tmp_path, strict=False)
        assert not deps.check_runtime(root=tmp_path, strict=True)
    with patch.object(deps.importlib, "import_module", side_effect=OSError("ABI")):
        assert not deps.check_runtime(root=tmp_path, strict=True)
    manifest.write_text('[project]\ndependencies=["absent-core"]\n')
    with patch.object(
        deps.metadata, "version", side_effect=metadata.PackageNotFoundError("absent-core")
    ):
        assert not deps.check_runtime(root=tmp_path, strict=False)
    with patch.object(deps, "check_runtime", return_value=False):
        assert deps.main(argv=["--strict"]) == 2
    assert deps.main(argv=["--strict"]) == 0


def test_exact_fallback_without_rapidfuzz():
    """Reproduce a missing package and compare every protein score to the fast implementation."""
    rows = []
    for raw, sequence in [("a", "ACX"), ("b", "ACAA"), ("c", "AT"), ("d", "ACX")]:
        rows.extend(
            [
                ("H", "S", raw, raw, "", "hierarchical_membership"),
                ("H", "S", raw, raw, sequence, "sequences"),
            ]
        )
    expected = hm.calculate(records=rows)
    original = builtins.__import__

    def unavailable(name, *args, **kwargs):
        """Simulate the failing import in an otherwise functional installation."""
        if name.startswith("rapidfuzz"):
            raise ModuleNotFoundError(name)
        return original(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=unavailable):
        assert hm.calculate(records=rows) == expected


def test_installer_and_launcher_interpreter(tmp_path, resource_db):
    """Exercise the real wrapper with an interpreter path containing a space."""
    install = str(deps.ROOT / "install_e3_python_app.sh")
    run = str(deps.ROOT / "run_e3_python_app.sh")
    assert subprocess.run(["bash", install, "--bogus"], check=False).returncode == 2
    subprocess.run(["bash", install, "--help"], check=True)
    output = subprocess.run(
        [
            "bash",
            run,
            "--python",
            sys.executable,
            "--resource-duckdb",
            str(resource_db),
            "--validate-only",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "VALID" in output.stdout and sys.executable in output.stderr
    with pytest.raises(subprocess.CalledProcessError):
        subprocess.run(["bash", install, "--python", "/bin/false", "--dev"], check=True)
    probe = tmp_path / "logged interpreter"
    log = tmp_path / "args"
    probe.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$E3_TEST_PROBE"\n')
    probe.chmod(0o700)
    command = ["bash", install, "--python", str(probe)]
    environment = {**os.environ, "E3_TEST_PROBE": str(log)}
    subprocess.run([*command, "--dev"], env=environment, check=True)
    assert log.read_text().splitlines()[:5] == [
        "-m",
        "pip",
        "install",
        "--editable",
        f"{deps.ROOT}[dev]",
    ]
    log.unlink()
    subprocess.run([*command, "--check-only"], env=environment, check=True)
    assert "install" not in log.read_text() and "--strict" in log.read_text()
