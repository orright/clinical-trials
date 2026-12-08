import subprocess
import sys


def test_standalone_worker_import_resolves_all_foreign_keys() -> None:
    """Regression guard: ARQ worker runs without app.main and must register all ORM tables."""
    code = (
        "import app.worker; "
        "from app.core.database import Base; "
        "names = [t.name for t in Base.metadata.sorted_tables]; "
        "assert 'organizations' in names and 'audit_logs' in names and 'users' in names, names"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"Worker metadata resolution failed:\n{proc.stderr}"
