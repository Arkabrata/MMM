"""API tests for the web UI backend (FastAPI TestClient; no browser, no network)."""

import json
import shutil
import time
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from mmm_tool.api import create_app

from .conftest import ROOT, make_data


@pytest.fixture
def project(tmp_path):
    """A project folder with the example configs and demo data."""
    shutil.copytree(ROOT / "configs", tmp_path / "configs")
    (tmp_path / "data").mkdir()
    for name in ["example_weekly.csv", "example_lift_tests.csv"]:
        shutil.copy(ROOT / "data" / name, tmp_path / "data")
    return tmp_path


@pytest.fixture
def client(project, tmp_path_factory):
    web = tmp_path_factory.mktemp("web")
    (web / "index.html").write_text("<!doctype html><div id=root></div>")
    return TestClient(create_app(project, password="", web_dir=web))


def fake_run(project: Path, name: str = "run_20260101_120000") -> Path:
    run = project / "outputs" / name
    run.mkdir(parents=True)
    pd.DataFrame(
        {
            "channel": ["x1", "x2", "All Channels"],
            "spend": [100.0, 50.0, 150.0],
            "share_of_spend": [0.67, 0.33, 1.0],
            "incremental_outcome": [500.0, 100.0, 600.0],
            "share_of_total_outcome": [0.4, 0.1, 0.5],
            "share_of_media_outcome": [0.83, 0.17, 1.0],
            "roi_mean": [5.0, 2.0, 4.0],
            "roi_ci_lower": [4.0, 1.5, 3.5],
            "roi_ci_upper": [6.0, 2.5, 4.5],
            "marginal_roi": [3.0, 1.2, None],
            "cost_per_incremental_kpi": [0.2, 0.5, 0.25],
        }
    ).to_csv(run / "channels.csv", index=False)
    pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=3, freq="W-MON"),
            "actual": [1, 2, 3],
            "predicted": [1, 2, 3],
            "predicted_ci_lower": [0, 1, 2],
            "predicted_ci_upper": [2, 3, 4],
            "baseline": [1, 1, 1],
        }  # fmt: skip
    ).to_csv(run / "fit.csv", index=False)
    info = {"data_path": "/x/example_weekly.csv", "channels": ["x1", "x2"], "converged": True, "quick_mode": False,
            "r_squared": 0.9, "mape": 0.05, "max_rhat": 1.01, "calibrated_channels": ["x2"], "periods": 3}  # fmt: skip
    (run / "run_info.json").write_text(json.dumps(info))
    (run / "model.pkl").write_bytes(b"not a real pickle")
    return run


# ---------------------------------------------------------------------------
# Status, configs, checks
# ---------------------------------------------------------------------------


def test_status(client):
    body = client.get("/api/status").json()
    assert body["auth_required"] is False and body["authenticated"] is True and body["runs"] == 0


def test_configs_lists_models_and_sources(client):
    configs = {c["id"]: c for c in client.get("/api/configs").json()}
    assert configs["configs/example.yaml"]["kind"] == "model"
    assert configs["configs/example.yaml"]["channels"] == 2
    assert configs["configs/example_calibrated.yaml"]["calibrated"] is True
    assert configs["configs/sources_example.yaml"]["kind"] == "sources"


def test_check_ok_with_lift_tests(client):
    body = client.post("/api/check", json={"config_id": "configs/example_calibrated.yaml"}).json()
    assert body["ok"] and body["periods"] == 179 and body["channels"] == ["x1", "x2"]
    assert {t["channel"] for t in body["lift_tests"]} == {"x1", "x2"}


def test_check_reports_data_problems(client, project):
    (project / "configs" / "broken.yaml").write_text(
        (project / "configs" / "example.yaml").read_text().replace("- x2", "- radio")
    )
    body = client.post("/api/check", json={"config_id": "configs/broken.yaml"}).json()
    assert body["ok"] is False and "radio" in body["error"]


@pytest.mark.parametrize(
    "config_id",
    [
        "../pyproject.toml",
        "configs/../../etc/passwd.yaml",
        "configs/sub/x.yaml",
        "other/x.yaml",
        "/etc/passwd",
    ],
)
def test_config_ids_cannot_escape_project(client, config_id):
    assert client.post("/api/check", json={"config_id": config_id}).status_code in (400, 404)


# ---------------------------------------------------------------------------
# Uploads
# ---------------------------------------------------------------------------


def test_upload_then_create_config_then_check(client, project):
    df = make_data().rename(
        columns={"date": "week", "sales": "revenue", "tv": "tv_spend", "search": "search_spend"}
    )
    res = client.post(
        "/api/uploads", files={"file": ("shop data.csv", df.to_csv(index=False), "text/csv")}
    )
    assert res.status_code == 200
    up = res.json()
    assert up["name"] == "shop_data" and up["rows"] == 104
    assert up["guesses"]["date_column"] == "week"
    assert up["guesses"]["target_column"] == "revenue"
    assert up["guesses"]["spend_columns"] == ["tv_spend", "search_spend"]

    lift = "channel,start_date,end_date,roi,roi_se\ntv_spend,2023-03-06,2023-04-24,2.0,0.4\n"
    lift_res = client.post(
        "/api/uploads/lift-tests", files={"file": ("lift.csv", lift, "text/csv")}
    ).json()
    assert lift_res["file"] == "lift_lift_tests.csv"

    body = {
        "name": "shop model", "date_column": "week", "target_column": "revenue",
        "spend_columns": ["tv_spend", "search_spend"], "control_columns": ["promo"],
        "roi_prior_median": 2.0, "lift_tests_file": lift_res["file"],
    }  # fmt: skip
    created = client.post(f"/api/uploads/{up['name']}/config", json=body)
    assert created.status_code == 200, created.text
    config_id = created.json()["config_id"]
    assert config_id == "uploads/shop_model.yaml"
    check = client.post("/api/check", json={"config_id": config_id}).json()
    assert check["ok"] and check["periods"] == 104 and len(check["lift_tests"]) == 1


def test_upload_rejects_non_csv(client):
    assert (
        client.post(
            "/api/uploads", files={"file": ("x.pkl", b"\x80\x04", "application/octet-stream")}
        ).status_code
        == 400
    )


def test_upload_config_rejects_bad_settings(client):
    client.post(
        "/api/uploads", files={"file": ("d.csv", make_data().to_csv(index=False), "text/csv")}
    )
    body = {"name": "m", "date_column": "date", "target_column": "sales", "spend_columns": ["tv"], "control_columns": ["tv"]}  # fmt: skip
    res = client.post("/api/uploads/d/config", json=body)
    assert res.status_code == 400 and "both media and control" in res.json()["detail"]
    assert client.post("/api/uploads/../config", json=body).status_code in (404, 405)


# ---------------------------------------------------------------------------
# Runs, files, optimisation
# ---------------------------------------------------------------------------


def test_runs_list_and_detail(client, project):
    fake_run(project)
    runs = client.get("/api/runs").json()
    assert [r["id"] for r in runs] == ["run_20260101_120000"]
    assert runs[0]["roi"] == 4.0 and runs[0]["calibrated_channels"] == ["x2"]
    detail = client.get("/api/runs/run_20260101_120000").json()
    assert len(detail["channel_table"]) == 3 and len(detail["fit"]) == 3
    assert detail["channel_table"][2]["marginal_roi"] is None  # NaN -> null
    assert "model.pkl" not in detail["files"]


def test_files_are_allowlisted(client, project):
    fake_run(project)
    assert client.get("/api/runs/run_20260101_120000/files/channels.csv").status_code == 200
    assert client.get("/api/runs/run_20260101_120000/files/model.pkl").status_code == 404
    assert client.get("/api/runs/run_20260101_120000/files/run_info.json").status_code == 404
    assert client.get("/api/runs/..%2Fsecret/files/channels.csv").status_code in (400, 404)
    assert client.get("/api/runs/not_a_run").status_code == 400


def test_optimize_validation(client, project):
    fake_run(project)
    res = client.post("/api/runs/run_20260101_120000/optimize", json={"goal": "target_roi"})
    assert res.status_code == 400 and "target" in res.json()["detail"]
    res = client.post(
        "/api/runs/run_20260101_120000/optimize",
        json={"default_bounds": {"max_cut": 2, "max_increase": 0.3}},
    )
    assert res.status_code == 422


# ---------------------------------------------------------------------------
# Jobs and data sources
# ---------------------------------------------------------------------------


def wait_for(client, job_id, timeout=120):
    for _ in range(timeout * 10):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_failed_job_reports_error(client, project):
    (project / "configs" / "bad.yaml").write_text(
        (project / "configs" / "example.yaml")
        .read_text()
        .replace("example_weekly.csv", "missing.csv")
    )
    job = client.post("/api/fits", json={"config_id": "configs/bad.yaml", "quick": True}).json()
    assert job["status"] in ("queued", "running")
    done = wait_for(client, job["id"])
    assert done["status"] == "failed" and "not found" in done["error"]
    assert any(j["id"] == job["id"] for j in client.get("/api/jobs").json())


def test_sources_status_never_returns_values(client, monkeypatch):
    monkeypatch.setenv("META_ACCESS_TOKEN", "EAAB-super-secret")
    monkeypatch.delenv("GOOGLE_ADS_DEVELOPER_TOKEN", raising=False)
    res = client.get("/api/sources")
    body = res.json()
    assert "EAAB-super-secret" not in res.text
    assert {"name": "META_ACCESS_TOKEN", "set": True, "optional": False} in body["credentials"][
        "meta"
    ]
    assert [c["id"] for c in body["configs"]] == ["configs/sources_example.yaml"]


def test_pull_job_with_fake_connectors(client, project, monkeypatch):
    from mmm_tool.connectors import sources

    from .test_connectors import FakeConnector, daily_rows

    monkeypatch.setattr(
        sources, "default_factory", lambda s: FakeConnector("INR", daily_rows("meta", 5.0))
    )
    (project / "configs" / "mine.yaml").write_text(
        "start_date: 2025-01-06\nend_date: 2025-02-02\noutput: ../data/media.csv\nsources:\n  - {type: meta, account_id: act_1}\n"
    )
    job = client.post("/api/sources/pull", json={"config_id": "configs/mine.yaml"}).json()
    done = wait_for(client, job["id"])
    assert done["status"] == "succeeded", done["error"]
    assert done["result"]["weeks"] == 4 and done["result"]["channels"][0]["channel"] == "meta"
    assert "Pulled 4 weeks" in done["log"]


# ---------------------------------------------------------------------------
# Password gate and web app
# ---------------------------------------------------------------------------


def test_password_gate(project):
    client = TestClient(create_app(project, password="s3cret-pw"))
    status = client.get("/api/status").json()
    assert status["auth_required"] is True and status["authenticated"] is False
    assert client.get("/api/runs").status_code == 401
    assert client.post("/api/login", json={"password": "wrong"}).status_code == 401
    assert client.get("/api/runs").status_code == 401
    res = client.post("/api/login", json={"password": "s3cret-pw"})
    assert res.status_code == 200 and "httponly" in res.headers["set-cookie"].lower()
    assert client.get("/api/runs").status_code == 200
    client.post("/api/logout")
    assert client.get("/api/runs").status_code == 401


def test_spa_routes_serve_index(client):
    page = client.get("/runs/run_x/optimise")
    assert "<div id=root>" in page.text and page.headers["cache-control"] == "no-cache"
    assert client.get("/api/nope").status_code == 404


def test_missing_build_explains_how_to_build(project, tmp_path_factory):
    client = TestClient(create_app(project, password="", web_dir=tmp_path_factory.mktemp("empty")))
    res = client.get("/")
    assert res.status_code == 503 and "npm --prefix frontend" in res.text


@pytest.mark.slow
def test_quick_fit_job_end_to_end(client):
    job = client.post("/api/fits", json={"config_id": "configs/example.yaml", "quick": True}).json()
    done = wait_for(client, job["id"], timeout=300)
    assert done["status"] == "succeeded", done["error"]
    run_id = done["result"]["run_id"]
    assert "Fitting Meridian" in done["log"]
    detail = client.get(f"/api/runs/{run_id}").json()
    assert len(detail["fit"]) == 179
    plan = client.post(f"/api/runs/{run_id}/optimize", json={"goal": "fixed"}).json()
    assert {a["channel"] for a in plan["allocation"]} == {"x1", "x2"}
    assert plan["totals"]["optimal_outcome"] >= plan["totals"]["current_outcome"] - 1
    saved = client.post(f"/api/runs/{run_id}/optimisations", json={"goal": "fixed"}).json()
    assert client.get(f"/api/runs/{run_id}").json()["optimisations"][0]["name"] == saved["name"]
