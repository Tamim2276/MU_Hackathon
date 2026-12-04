import pathlib
import subprocess
import sys


def test_architecture_contracts_hold() -> None:
    backend = pathlib.Path(__file__).resolve().parents[2]
    lint_imports = pathlib.Path(sys.executable).parent / "lint-imports"
    result = subprocess.run(
        [str(lint_imports), "--config", str(backend / "importlinter.ini")],
        cwd=backend,
        capture_output=True,
        text=True,
        encoding="utf-8",  # Windows would otherwise decode the report as cp1252
        errors="replace",
    )
    assert result.returncode == 0, result.stdout + result.stderr
