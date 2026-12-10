import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    root: Path = field(default_factory=lambda: Path(os.environ.get("WORKBENCH_ROOT", Path(__file__).resolve().parents[2])).resolve())
    database_url: str = field(default_factory=lambda: os.environ.get("WORKBENCH_DATABASE_URL", "postgresql+psycopg://workbench@127.0.0.1:54329/amp_workbench"))
    redis_url: str = field(default_factory=lambda: os.environ.get("WORKBENCH_REDIS_URL", "redis://127.0.0.1:56379/0"))
    amp_python: str = field(default_factory=lambda: os.environ.get("WORKBENCH_AMP_PYTHON", str(Path.home() / ".local/share/amp-routing/venv/bin/python")))
    lease_seconds: int = 60
    data_dir: Path | None = field(default_factory=lambda: Path(os.environ["WORKBENCH_DATA_DIR"]).resolve()
                                  if os.environ.get("WORKBENCH_DATA_DIR") else None)

    @property
    def data(self):
        return self.data_dir or self.root / ".local/workbench"

    @property
    def frontend(self):
        return Path(os.environ.get("WORKBENCH_WEB_DIST", self.root / "workbench/web/dist"))
