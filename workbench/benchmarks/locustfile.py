"""Closed-loop read workload for the isolated API; never submits evaluations."""
import json
import os
from pathlib import Path
import random

import gevent
from locust import HttpUser, constant, events, task

IDS = json.loads(Path(os.environ["WORKBENCH_BENCHMARK_IDS"]).read_text())
random.seed(1701)


@events.init.add_listener
def configure_measurement(environment, **_):
    metadata = {"warmup_s": float(os.environ.get("WORKBENCH_BENCHMARK_WARMUP_S", "5"))}
    target = Path(os.environ["WORKBENCH_BENCHMARK_STAGE_METADATA"])
    def ready(user_count, **_):
        metadata["spawned_users"] = user_count
        def reset():
            import time
            environment.stats.reset_all()
            metadata["measurement_started_at"] = time.time()
            target.write_text(json.dumps(metadata, indent=2))
        gevent.spawn_later(metadata["warmup_s"], reset)
    environment.events.spawning_complete.add_listener(ready)


class WorkbenchReader(HttpUser):
    wait_time = constant(0)

    def on_start(self):
        if self.host != "http://127.0.0.1:8766":
            raise RuntimeError("This workload is restricted to the isolated API on port 8766")

    @task(3)
    def history(self):
        self.client.get("/api/experiments?limit=100&offset=0", name="GET /api/experiments (100 records)", timeout=10)

    @task(2)
    def stats(self):
        self.client.get("/api/experiments/stats", name="GET /api/experiments/stats", timeout=10)

    @task(2)
    def detail(self):
        self.client.get(f"/api/experiments/{random.choice(IDS)}", name="GET /api/experiments/:id", timeout=10)

    @task(1)
    def events(self):
        self.client.get(f"/api/experiments/{random.choice(IDS)}/events", name="GET /api/experiments/:id/events", timeout=10)

    @task(1)
    def configurations(self):
        self.client.get("/api/configurations", name="GET /api/configurations", timeout=10)

    @task(1)
    def catalog(self):
        self.client.get("/api/catalog", name="GET /api/catalog", timeout=10)
