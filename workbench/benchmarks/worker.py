"""Run the real RQ worker with only its external execution command replaced."""
import os
from pathlib import Path
import re
import sys
from sqlalchemy.engine import make_url

from amp_workbench import worker
from amp_workbench.settings import Settings


def synthetic_command(settings, snapshot, spec, output):
    if spec["mode"] != "preflight":
        raise ValueError("The benchmark worker accepts synthetic preflight jobs only")
    return [sys.executable, str(Path(__file__).with_name("fixture.py")), "--delay", "0.1"]


def main():
    settings = Settings()
    expected_root = settings.root / ".local/loadtests"
    database = make_url(settings.database_url)
    options = database.query.get("options", "")
    isolated_database = (database.get_backend_name() == "postgresql"
        and database.host in {"127.0.0.1", "localhost"} and database.port == 54329
        and isinstance(options, str) and re.fullmatch(r"-csearch_path=wb_loadtest_[0-9a-f]{32}", options))
    if (os.environ.get("WORKBENCH_BENCHMARK") != "1"
            or not settings.data.resolve().is_relative_to(expected_root.resolve())
            or not isolated_database
            or settings.redis_url != "redis://127.0.0.1:56380/0"):
        raise RuntimeError("Refusing to run a synthetic worker outside the isolated benchmark environment")
    # RQ forks its work horse on Linux. The child inherits this module-level
    # replacement; submission/dispatch/claiming/leases/guardian remain unchanged.
    worker.run_command = synthetic_command
    worker.worker_main()


if __name__ == "__main__":
    main()
