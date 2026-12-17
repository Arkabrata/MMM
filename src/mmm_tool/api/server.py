"""HTTP API for the React web UI. Start with ``mmm-tool ui``.

Everything is relative to the project folder (the working directory): model configs in ``configs/``, uploads in ``data/uploads/``, runs in ``outputs/``. Every path a request can name is matched against a strict pattern and resolved inside those folders.

Fits and data pulls run as background jobs (see ``jobs.py``); the UI polls ``/api/jobs/{id}``.

Safety: ``model.pkl`` (a pickle) is only ever loaded from run folders under ``outputs/`` that this tool wrote; uploads are CSV only and never unpickled.
"""

from __future__ import annotations

import hmac
import json
import math
import os
import re
import secrets
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import pandas as pd
import yaml
from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from mmm_tool.api.jobs import JobRunner
from mmm_tool.calibration import CalibrationError, load_lift_tests
from mmm_tool.config import ADSTOCK_TYPES, ConfigError, load_config
from mmm_tool.data import DataError, check_data, load_data

PASSWORD_ENV = "MMM_APP_PASSWORD"
SESSION_COOKIE = "mmm_session"
ALL_CHANNELS = "All Channels"
CONFIG_ID = re.compile(r"^(configs|uploads)/([A-Za-z0-9][A-Za-z0-9_.-]*\.ya?ml)$")
RUN_ID = re.compile(r"^run_\d{8}_\d{6}(_\d+)?$")
SAFE_NAME = re.compile(r"[^A-Za-z0-9_-]+")
DOWNLOADABLE = {
    "channels.csv": "text/csv",
    "fit.csv": "text/csv",
    "calibration.csv": "text/csv",
    "convergence.csv": "text/csv",
    "meridian_report.html": "text/html",
    "posterior.nc": "application/x-netcdf",
    "model_fit.png": "image/png",
    "roi.png": "image/png",
}
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
WEB_DIR = (
    Path(__file__).resolve().parent.parent / "web"
)  # built React app (frontend/ -> npm run build)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """DataFrame -> JSON-safe records (NaN -> null, timestamps -> ISO dates)."""
    return json.loads(df.to_json(orient="records", date_format="iso"))


def clean(value: Any) -> Any:
    """Make numpy / NaN values JSON-safe."""
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [clean(v) for v in value]
    if hasattr(value, "item") and not isinstance(value, str):
        value = value.item()
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


def bad_request(message: str) -> HTTPException:
    return HTTPException(status_code=400, detail=message)


class Project:
    """Resolves ids from requests to paths inside the project, refusing anything else."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.configs = self.root / "configs"
        self.uploads = self.root / "data" / "uploads"
        self.outputs = self.root / "outputs"

    def config_path(self, config_id: str) -> Path:
        match = CONFIG_ID.match(config_id)
        if not match:
            raise bad_request(f"Invalid config id: {config_id!r}")
        folder = self.configs if match.group(1) == "configs" else self.uploads
        path = (folder / match.group(2)).resolve()
        if path.parent != folder.resolve() or not path.exists():
            raise HTTPException(status_code=404, detail=f"Config not found: {config_id}")
        return path

    def config_id(self, path: Path) -> str | None:
        path = path.resolve()
        for prefix, folder in (("configs", self.configs), ("uploads", self.uploads)):
            if path.parent == folder.resolve():
                return f"{prefix}/{path.name}"
        return None

    def run_path(self, run_id: str) -> Path:
        if not RUN_ID.match(run_id):
            raise bad_request(f"Invalid run id: {run_id!r}")
        path = self.outputs / run_id
        if not (path / "run_info.json").exists():
            raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
        return path

    def all_configs(self) -> list[dict[str, Any]]:
        out = []
        for prefix, folder in (("configs", self.configs), ("uploads", self.uploads)):
            for path in sorted(folder.glob("*.yaml")) if folder.exists() else []:
                try:
                    raw = yaml.safe_load(path.read_text()) or {}
                except yaml.YAMLError:
                    raw = {}
                kind = (
                    "sources"
                    if isinstance(raw, dict) and isinstance(raw.get("sources"), list)
                    else "model"
                )
                item = {
                    "id": f"{prefix}/{path.name}",
                    "name": path.name,
                    "location": prefix,
                    "kind": kind,
                }
                if kind == "model" and isinstance(raw, dict):
                    item["channels"] = len(raw.get("spend_columns") or [])
                    item["data"] = Path(str(raw.get("data_path", ""))).name
                    item["calibrated"] = bool(raw.get("lift_tests"))
                out.append(item)
        return out


def run_summary(run: Path) -> dict[str, Any]:
    info = json.loads((run / "run_info.json").read_text())
    when = datetime.strptime(run.name[4:19], "%Y%m%d_%H%M%S")
    summary = {
        "id": run.name,
        "created": when.isoformat(),
        "data": Path(info.get("data_path", "")).name,
        "channels": info.get("channels", []),
        "converged": info.get("converged"),
        "quick": info.get("quick_mode", False),
        "r_squared": info.get("r_squared"),
        "mape": info.get("mape"),
        "max_rhat": info.get("max_rhat"),
        "calibrated_channels": info.get("calibrated_channels", []),
        "geos": info.get("geos", 1),
        "periods": info.get("periods"),
    }
    channels_csv = run / "channels.csv"
    if channels_csv.exists():
        total = pd.read_csv(channels_csv, index_col="channel")
        if ALL_CHANNELS in total.index:
            summary["roi"] = total.loc[ALL_CHANNELS, "roi_mean"]
            summary["spend"] = total.loc[ALL_CHANNELS, "spend"]
    return clean(summary)


# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------


class ConfigRef(BaseModel):
    config_id: str


class FitRequest(BaseModel):
    config_id: str
    quick: bool = False


class UploadConfigRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    date_column: str
    target_column: str
    kpi_type: Literal["revenue", "non_revenue"] = "revenue"
    spend_columns: list[str] = Field(min_length=1)
    control_columns: list[str] = []
    geo_column: str | None = None
    population_column: str | None = None
    adstock: str = "geometric"
    adstock_max_lag: int = Field(8, ge=1, le=104)
    knots: int | Literal["auto"] = "auto"
    roi_prior_median: float | None = Field(None, gt=0)
    roi_prior_sigma: float | None = Field(None, gt=0)
    lift_tests_file: str | None = None


class ChannelBound(BaseModel):
    max_cut: float = Field(0.3, ge=0, le=1)
    max_increase: float = Field(0.3, ge=0)


class OptimizeRequest(BaseModel):
    goal: Literal["fixed", "target_roi", "target_mroi"] = "fixed"
    budget: float | None = Field(None, gt=0)
    target: float | None = Field(None, gt=0)
    default_bounds: ChannelBound = ChannelBound()
    channel_bounds: dict[str, ChannelBound] = {}


class LoginRequest(BaseModel):
    password: str


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------


def create_app(
    root: Path | None = None, *, password: str | None = None, web_dir: Path | None = None
) -> FastAPI:
    project = Project(root or Path.cwd())
    password = password if password is not None else os.environ.get(PASSWORD_ENV, "")
    web_dir = web_dir or WEB_DIR
    jobs = JobRunner()
    sessions: set[str] = set()

    app = FastAPI(
        title="mmm-tool", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None
    )
    app.state.jobs = jobs
    app.state.project = project

    @lru_cache(maxsize=3)
    def model_for(run_dir: str):
        from mmm_tool.optimize import load_model

        return load_model(run_dir)  # only reached with folders validated by project.run_path

    # -- auth -----------------------------------------------------------------

    def authenticated(request: Request) -> bool:
        if not password:
            return True
        token = request.cookies.get(SESSION_COOKIE, "")
        return any(hmac.compare_digest(token, s) for s in sessions)

    @app.middleware("http")
    async def require_login(request: Request, call_next):
        path = request.url.path
        public = path in ("/api/status", "/api/login", "/api/logout") or not path.startswith(
            "/api/"
        )
        if not public and not authenticated(request):
            return JSONResponse({"detail": "Sign in required"}, status_code=401)
        return await call_next(request)

    @app.get("/api/status")
    def status(request: Request) -> dict[str, Any]:
        runs = [p for p in project.outputs.glob("run_*") if (p / "run_info.json").exists()] if project.outputs.exists() else []  # fmt: skip
        return {
            "project": project.root.name,
            "auth_required": bool(password),
            "authenticated": authenticated(request),
            "runs": len(runs),
            "busy": jobs.busy(),
        }

    @app.post("/api/login")
    def login(body: LoginRequest, response: Response) -> dict[str, bool]:
        if not password:
            return {"ok": True}
        if not hmac.compare_digest(body.password.encode(), password.encode()):
            time.sleep(0.5)  # slow down guessing
            raise HTTPException(status_code=401, detail="Incorrect password")
        token = secrets.token_urlsafe(32)
        sessions.add(token)
        response.set_cookie(
            SESSION_COOKIE, token, httponly=True, samesite="strict", max_age=12 * 3600
        )
        return {"ok": True}

    @app.post("/api/logout")
    def logout(request: Request, response: Response) -> dict[str, bool]:
        sessions.discard(request.cookies.get(SESSION_COOKIE, ""))
        response.delete_cookie(SESSION_COOKIE)
        return {"ok": True}

    # -- configs and checks ---------------------------------------------------

    @app.get("/api/configs")
    def list_configs() -> list[dict[str, Any]]:
        return project.all_configs()

    @app.get("/api/configs/{location}/{name}")
    def get_config(location: str, name: str) -> dict[str, Any]:
        path = project.config_path(f"{location}/{name}")
        return {"id": f"{location}/{name}", "name": name, "text": path.read_text()}

    @app.post("/api/check")
    def check(body: ConfigRef) -> dict[str, Any]:
        path = project.config_path(body.config_id)
        try:
            config = load_config(path)
            df = load_data(config)
            report = check_data(df, config)
        except (ConfigError, DataError) as err:
            return {"ok": False, "error": str(err)}
        result: dict[str, Any] = {
            "ok": True,
            "periods": report.n_periods,
            "geos": report.n_geos,
            "start": report.start.date().isoformat(),
            "end": report.end.date().isoformat(),
            "warnings": report.warnings,
            "channels": config.channels,
            "controls": config.control_columns,
            "kpi_type": config.kpi_type,
            "lift_tests": [],
        }
        if config.lift_tests:
            try:
                tests = load_lift_tests(config.lift_tests, config, df)
            except CalibrationError as err:
                return {**result, "ok": False, "error": f"Lift tests: {err}"}
            table = tests.table.assign(
                start_date=tests.table["start_date"].dt.date.astype(str),
                end_date=tests.table["end_date"].dt.date.astype(str),
            )
            result["lift_tests"] = records(table)
        return result

    # -- uploads ----------------------------------------------------------------

    async def save_upload(file: UploadFile, stem: str) -> Path:
        data = await file.read()
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="File too large (max 200 MB)")
        project.uploads.mkdir(parents=True, exist_ok=True)
        path = project.uploads / f"{stem}.csv"
        path.write_bytes(data)
        return path

    @app.post("/api/uploads")
    async def upload_data(file: UploadFile = File(...)) -> dict[str, Any]:
        if not (file.filename or "").lower().endswith(".csv"):
            raise bad_request("Upload a .csv file")
        stem = SAFE_NAME.sub("_", Path(file.filename).stem).strip("_") or "upload"
        path = await save_upload(file, stem)
        try:
            df = pd.read_csv(path)
        except Exception as err:
            path.unlink(missing_ok=True)
            raise bad_request(f"Could not read the CSV: {err}") from err
        numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]

        def guess(options: list[str], *names: str) -> str | None:
            return next((c for c in options if any(n in c.lower() for n in names)), None)

        columns = [str(c) for c in df.columns]
        return {
            "name": stem,
            "rows": len(df),
            "columns": columns,
            "numeric_columns": [str(c) for c in numeric],
            "preview": records(df.head(10).astype(object).where(df.head(10).notna(), None)),
            "guesses": {
                "date_column": guess(columns, "date", "week", "time"),
                "target_column": guess(numeric, "revenue", "sales", "kpi", "conversions"),
                "spend_columns": [
                    c for c in numeric if "spend" in c.lower() or "cost" in c.lower()
                ],
                "geo_column": guess(columns, "region", "geo", "dma", "state", "market"),
                "population_column": guess(numeric, "population", "pop"),
            },
        }

    @app.post("/api/uploads/lift-tests")
    async def upload_lift_tests(file: UploadFile = File(...)) -> dict[str, str]:
        stem = (
            SAFE_NAME.sub("_", Path(file.filename or "lift_tests").stem).strip("_") or "lift_tests"
        )
        path = await save_upload(file, f"{stem}_lift_tests")
        return {"file": path.name}

    @app.post("/api/uploads/{name}/config")
    def create_upload_config(name: str, body: UploadConfigRequest) -> dict[str, Any]:
        stem = SAFE_NAME.sub("_", name).strip("_")
        if stem != name or not (project.uploads / f"{stem}.csv").exists():
            raise HTTPException(status_code=404, detail=f"Upload not found: {name}")
        config_name = SAFE_NAME.sub("_", body.name).strip("_") or stem
        cfg: dict[str, Any] = {
            "data_path": f"{stem}.csv",
            "date_column": body.date_column,
            "target_column": body.target_column,
            "kpi_type": body.kpi_type,
            "spend_columns": body.spend_columns,
            "control_columns": body.control_columns,
            "adstock": body.adstock if body.adstock in ADSTOCK_TYPES else "geometric",
            "adstock_max_lag": body.adstock_max_lag,
            "knots": body.knots,
            "output_dir": "../../outputs",
        }
        if body.geo_column:
            cfg.update(geo_column=body.geo_column, population_column=body.population_column)
        if body.roi_prior_median:
            cfg["roi_prior"] = {
                "mu": round(math.log(body.roi_prior_median), 4),
                "sigma": body.roi_prior_sigma or 0.5,
            }
        if body.lift_tests_file:
            if not re.fullmatch(r"[A-Za-z0-9_-]+_lift_tests\.csv", body.lift_tests_file):
                raise bad_request("Invalid lift-test file")
            cfg["lift_tests"] = body.lift_tests_file
        path = project.uploads / f"{config_name}.yaml"
        path.write_text(yaml.safe_dump(cfg, sort_keys=False))
        try:
            load_config(path)
        except ConfigError as err:
            path.unlink(missing_ok=True)
            raise bad_request(str(err)) from err
        return {"config_id": f"uploads/{path.name}"}

    # -- jobs -------------------------------------------------------------------

    @app.post("/api/fits")
    def start_fit(body: FitRequest) -> dict[str, Any]:
        path = project.config_path(body.config_id)

        def work() -> dict[str, Any]:
            from mmm_tool.pipeline import run_fit

            config = load_config(path)
            df = load_data(config)
            check_data(df, config)
            tests = load_lift_tests(config.lift_tests, config, df) if config.lift_tests else None
            result = run_fit(config, df, quick=body.quick, lift_tests=tests)
            return {
                "run_id": result.run_dir.name,
                "converged": result.converged,
                "summary": result.summary,
            }

        label = f"Fit {path.name}" + (" (quick)" if body.quick else "")
        return jobs.submit("fit", label, work).to_dict()

    @app.get("/api/jobs")
    def list_jobs() -> list[dict[str, Any]]:
        return [j.to_dict(include_log=False) for j in jobs.list()]

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return job.to_dict()

    # -- runs -------------------------------------------------------------------

    @app.get("/api/runs")
    def list_runs() -> list[dict[str, Any]]:
        if not project.outputs.exists():
            return []
        runs = [
            p
            for p in project.outputs.glob("run_*")
            if RUN_ID.match(p.name) and (p / "run_info.json").exists()
        ]
        return [run_summary(p) for p in sorted(runs, reverse=True)]

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        run = project.run_path(run_id)
        detail = run_summary(run)
        detail["info"] = clean(json.loads((run / "run_info.json").read_text()))
        detail["channel_table"] = records(pd.read_csv(run / "channels.csv"))
        fit = run / "fit.csv"
        detail["fit"] = records(pd.read_csv(fit)) if fit.exists() else []
        calibration = run / "calibration.csv"
        detail["calibration"] = records(pd.read_csv(calibration)) if calibration.exists() else []
        saved = []
        for folder in (
            sorted((run / "optimisations").glob("opt_*"), reverse=True)
            if (run / "optimisations").exists()
            else []
        ):
            summary = folder / "summary.json"
            if summary.exists():
                saved.append({"name": folder.name, **json.loads(summary.read_text())})
        detail["optimisations"] = saved
        detail["files"] = [name for name in DOWNLOADABLE if (run / name).exists()]
        return detail

    @app.get("/api/runs/{run_id}/files/{name}")
    def get_file(run_id: str, name: str) -> FileResponse:
        run = project.run_path(run_id)
        if name not in DOWNLOADABLE or not (run / name).exists():
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(run / name, media_type=DOWNLOADABLE[name], filename=name)

    def plan_for(run_id: str, body: OptimizeRequest):
        from mmm_tool.optimize import Bounds, OptimizeError, optimize

        run = project.run_path(run_id)
        if body.goal != "fixed" and body.target is None:
            raise bad_request("Set a target for this goal")
        try:
            return run, optimize(
                model_for(str(run)),
                budget=body.budget if body.goal == "fixed" else None,
                target_roi=body.target if body.goal == "target_roi" else None,
                target_mroi=body.target if body.goal == "target_mroi" else None,
                bounds=Bounds(
                    lower=body.default_bounds.max_cut, upper=body.default_bounds.max_increase
                ),
                channel_bounds={
                    ch: Bounds(lower=b.max_cut, upper=b.max_increase)
                    for ch, b in body.channel_bounds.items()
                },
            )
        except OptimizeError as err:
            raise bad_request(str(err)) from err

    @app.post("/api/runs/{run_id}/optimize")
    def run_optimize(run_id: str, body: OptimizeRequest) -> dict[str, Any]:
        _, plan = plan_for(run_id, body)
        return clean(
            {
                "totals": plan.totals,
                "allocation": records(plan.allocation.reset_index()),
                "response_curves": records(plan.response_curves),
            }
        )

    @app.post("/api/runs/{run_id}/optimisations")
    def save_optimisation(run_id: str, body: OptimizeRequest) -> dict[str, str]:
        from mmm_tool.optimize import save_plan

        run, plan = plan_for(run_id, body)
        out = save_plan(plan, run, datetime.now().strftime("opt_%Y%m%d_%H%M%S"))
        return {"name": out.name}

    # -- data sources ---------------------------------------------------------------

    @app.get("/api/sources")
    def sources_status() -> dict[str, Any]:
        from mmm_tool.connectors import load_dotenv
        from mmm_tool.connectors.google_ads import LOGIN_CUSTOMER_ENV, REQUIRED_ENV
        from mmm_tool.connectors.meta import TOKEN_ENV

        load_dotenv(project.root / ".env")

        def status(names: list[str], optional: list[str] = ()) -> list[dict[str, Any]]:
            return [
                {"name": n, "set": bool(os.environ.get(n)), "optional": n in optional}
                for n in names
            ]

        return {
            "configs": [c for c in project.all_configs() if c["kind"] == "sources"],
            "credentials": {
                "meta": status([TOKEN_ENV]),
                "google_ads": status([*REQUIRED_ENV, LOGIN_CUSTOMER_ENV], [LOGIN_CUSTOMER_ENV]),
            },
        }

    @app.post("/api/sources/pull")
    def start_pull(body: ConfigRef) -> dict[str, Any]:
        from mmm_tool.connectors import load_dotenv, load_sources_config, pull

        path = project.config_path(body.config_id)
        load_dotenv(project.root / ".env")
        config = load_sources_config(path)  # validate before queueing

        def work() -> dict[str, Any]:
            result = pull(config)
            result.print()
            weekly = result.weekly.assign(week=result.weekly["week"].dt.strftime("%Y-%m-%d"))
            return clean(
                {
                    "output": result.output.name,
                    "weeks": len(result.weekly),
                    "start": result.start.isoformat(),
                    "end": result.end.isoformat(),
                    "currency": result.currency,
                    "warnings": result.warnings,
                    "channels": [
                        {
                            "channel": c,
                            "spend": float(result.weekly[f"{c}_spend"].sum()),
                            "impressions": int(result.weekly[f"{c}_impressions"].sum()),
                        }
                        for c in result.channels
                    ],
                    "preview": records(weekly.tail(12)),
                    "model_config_id": project.config_id(result.model_config)
                    if result.model_config
                    else None,
                }
            )

        return jobs.submit("pull", f"Pull {path.name}", work).to_dict()

    # -- errors --------------------------------------------------------------------

    @app.exception_handler(ConfigError)
    @app.exception_handler(DataError)
    @app.exception_handler(CalibrationError)
    async def user_error(_: Request, err: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(err)}, status_code=400)

    from mmm_tool.connectors import ConnectorError, SourcesConfigError

    app.add_exception_handler(SourcesConfigError, user_error)
    app.add_exception_handler(ConnectorError, user_error)

    # -- web app -------------------------------------------------------------------

    index = web_dir / "index.html"
    if (web_dir / "assets").exists():
        app.mount("/assets", StaticFiles(directory=web_dir / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        static = (web_dir / path).resolve()
        if path and static.is_file() and static.parent == web_dir.resolve():
            return FileResponse(static)  # favicon etc. at the top level of the build
        if index.exists():
            # Always revalidate the page so a new build's asset names are picked up after upgrades.
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(
            "<h1>mmm-tool</h1><p>The web UI has not been built. Run <code>npm --prefix frontend ci && "
            "npm --prefix frontend run build</code>, then restart <code>mmm-tool ui</code>. "
            "The API is running: see <a href='/api/docs'>/api/docs</a>.</p>",
            status_code=503,
        )

    return app
