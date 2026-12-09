from amp_workbench.db import Experiment


def test_history_pagination_and_deep_links_reach_older_experiments(client, store, config):
    with store.session() as session:
        rows = [Experiment(name=f"Run {index}", config_id=config.id, mode="preflight", status="completed",
                           spec={"tasks": ["cube_lifting"], "episodes": 1}, created_at=float(index)) for index in range(205)]
        session.add_all(rows)
        session.flush()
        oldest_id = rows[0].id
    pages = [client.get("/api/experiments", params={"limit": 100, "offset": offset}).json() for offset in (0, 100, 200)]
    assert [len(page) for page in pages] == [100, 100, 5]
    assert len({row["id"] for page in pages for row in page}) == 205
    assert pages[0][0]["name"] == "Run 204"
    assert pages[-1][-1]["id"] == oldest_id
    assert client.get(f"/api/experiments/{oldest_id}").json()["name"] == "Run 0"
    assert client.get("/api/experiments", params={"offset": -1}).status_code == 422


def test_dashboard_stats_cover_whole_history_not_only_loaded_page(client, store, config):
    with store.session() as session:
        for index in range(105):
            session.add(Experiment(name=f"Run {index}", config_id=config.id, mode="evaluation", status="running" if index == 0 else "completed",
                                   origin="imported" if index < 2 else "workbench", spec={"tasks": ["cube_lifting"], "episodes": 1},
                                   report=None if index == 0 else {"summary": {"scored": 1, "model_requests": 2}}))
    response = client.get("/api/experiments/stats")
    assert response.status_code == 200
    assert response.json() == {"total": 105, "imported": 2, "queued": 0, "running": 1, "cancelling": 0,
                               "scored_episodes": 104, "model_requests": 208}
    assert len(client.get("/api/experiments").json()) == 100


def test_empty_history_stats_are_zero(client):
    assert set(client.get("/api/experiments/stats").json().values()) == {0}
