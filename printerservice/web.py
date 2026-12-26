"""Weboberfläche: Übersicht, Jobs, Zeitpläne, Einstellungen, Quittungen, Verlauf."""

from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

import preview
import runner
import store
from printer_manager import check_printer, print_receipt
from receipts.backup import print_receipt as print_backup_receipt

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=BASE_DIR / "templates")
router = APIRouter()

BROWSE_ROOTS = ("/mnt", "/data")


# ------------------------------------------------------------ Helfer

def _fmt_dt(value) -> str:
    if not value:
        return "–"
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    today = runner.now().date()
    if value.date() == today:
        return "heute " + value.strftime("%H:%M")
    days = (value.date() - today).days
    if days == 1:
        return "morgen " + value.strftime("%H:%M")
    if days == -1:
        return "gestern " + value.strftime("%H:%M")
    return value.strftime("%d.%m.%Y %H:%M")


def _duration(run) -> str:
    if not run["finished"]:
        start = datetime.fromisoformat(run["started"])
        secs = int((runner.now() - start).total_seconds())
    else:
        secs = int((datetime.fromisoformat(run["finished"]) - datetime.fromisoformat(run["started"])).total_seconds())
    h, rest = divmod(max(secs, 0), 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


templates.env.filters["dt"] = _fmt_dt
templates.env.globals["run_status"] = runner.run_status
templates.env.globals["duration"] = _duration
templates.env.globals["MODE_LABEL"] = {"local": "Lokal", "remote": "Remote"}


def _render(request: Request, name: str, **context) -> HTMLResponse:
    context.setdefault("msg", request.query_params.get("msg"))
    context.setdefault("err", request.query_params.get("err"))
    context["nav"] = name.split(".")[0]
    return templates.TemplateResponse(request, name, context)


def _redirect(url: str, msg: str = "", err: str = "") -> RedirectResponse:
    sep = "&" if "?" in url else "?"
    if msg:
        url += f"{sep}msg={quote(msg)}"
    elif err:
        url += f"{sep}err={quote(err)}"
    return RedirectResponse(url, status_code=303)


def _errors(error: ValidationError) -> list[str]:
    result = []
    for e in error.errors():
        text = e["msg"].removeprefix("Value error, ")
        loc = ".".join(str(x) for x in e["loc"] if not isinstance(x, int))
        if loc and loc not in ("jobs",) and e["type"] not in ("value_error",):
            text = f"{loc}: {text}"
        result.append(text)
    return result


# --------------------------------------------------------- Übersicht

@router.get("/", response_class=HTMLResponse)
def index(request: Request):
    config = store.load_config()
    last = runner.last_runs()
    rows = []
    for job in config.jobs:
        entry = {"job": job, "modes": []}
        if job.has_local:
            entry["modes"].append(("local", job.local_cron, last.get((job.id, "local"))))
        if job.remote_enabled:
            entry["modes"].append(("remote", job.remote_cron, last.get((job.id, "remote"))))
        rows.append(entry)
    return _render(
        request, "index.html",
        rows=rows,
        running=runner.running_runs(),
        next_fire=lambda expr: runner.next_fire(expr) if expr else None,
        missing_settings=not config.settings.remote_host and any(j.remote_enabled for j in config.jobs),
    )


@router.get("/api/printer")
def api_printer():
    return {"online": check_printer()}


# ------------------------------------------------------------- Jobs

def _job_form_values(job: store.Job | None) -> dict:
    if job is None:
        return {
            "id": "", "name": "", "enabled": True, "source": "", "destination": "",
            "snapshot_dir": "", "keep_snapshots": 4, "excludes": "", "local_cron": "",
            "remote_enabled": False, "remote_destination": "", "remote_bwlimit": "",
            "remote_cron": "",
        }
    values = job.model_dump()
    values["excludes"] = "\n".join(job.excludes)
    values["remote_bwlimit"] = "" if job.remote_bwlimit is None else job.remote_bwlimit
    return values


@router.get("/jobs/new", response_class=HTMLResponse)
def job_new(request: Request):
    return _render(request, "job.html", values=_job_form_values(None), original_id="", errors=[],
                   settings=store.load_config().settings)


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_edit(request: Request, job_id: str):
    job = store.load_config().job(job_id)
    if job is None:
        raise HTTPException(404, "Job nicht gefunden")
    return _render(request, "job.html", values=_job_form_values(job), original_id=job_id, errors=[],
                   settings=store.load_config().settings, runs=runner.list_runs(job_id, 10))


@router.post("/jobs/save", response_class=HTMLResponse)
async def job_save(request: Request):
    form = await request.form()
    original_id = str(form.get("original_id", ""))
    values = {
        "id": str(form.get("id", "")).strip(),
        "name": str(form.get("name", "")),
        "enabled": form.get("enabled") == "on",
        "source": str(form.get("source", "")).strip(),
        "destination": str(form.get("destination", "")).strip(),
        "snapshot_dir": str(form.get("snapshot_dir", "")).strip(),
        "keep_snapshots": str(form.get("keep_snapshots", "4")).strip() or "4",
        "excludes": str(form.get("excludes", "")),
        "local_cron": str(form.get("local_cron", "")),
        "remote_enabled": form.get("remote_enabled") == "on",
        "remote_destination": str(form.get("remote_destination", "")).strip(),
        "remote_bwlimit": str(form.get("remote_bwlimit", "")).strip(),
        "remote_cron": str(form.get("remote_cron", "")),
    }

    config = store.load_config()
    errors: list[str] = []
    try:
        job = store.Job(**{
            **values,
            "excludes": values["excludes"].splitlines(),
            "remote_bwlimit": values["remote_bwlimit"] or None,
        })
        if job.id != original_id and config.job(job.id):
            raise ValueError(f"Es gibt bereits einen Job mit der ID '{job.id}'")
        jobs = [j for j in config.jobs if j.id != original_id] if original_id else list(config.jobs)
        if original_id:
            index = next((i for i, j in enumerate(config.jobs) if j.id == original_id), len(jobs))
            jobs.insert(index, job)
        else:
            jobs.append(job)
        config.jobs = jobs
        store.save_config(config)
    except ValidationError as error:
        errors = _errors(error)
    except ValueError as error:
        errors = [str(error)]

    if errors:
        return _render(request, "job.html", values=values, original_id=original_id, errors=errors,
                       settings=config.settings)

    msg = f"Job „{job.name}“ gespeichert."
    if job.source and not Path(job.source).exists():
        msg += f" Achtung: Quelle {job.source} existiert im Container nicht – ist der Pfad im Docker-Template gemappt?"
    return _redirect("/", msg=msg)


@router.post("/jobs/{job_id}/delete")
def job_delete(job_id: str):
    config = store.load_config()
    config.jobs = [j for j in config.jobs if j.id != job_id]
    store.save_config(config)
    return _redirect("/", msg=f"Job {job_id} gelöscht. Backups und Snapshots auf der Platte bleiben erhalten.")


@router.post("/jobs/{job_id}/run")
def job_run(job_id: str, mode: str = Form(...), dry_run: str = Form("0")):
    try:
        run_id = runner.start_run(job_id, mode, dry_run=dry_run == "1")
    except ValueError as error:
        return _redirect("/", err=str(error))
    return _redirect(f"/runs/{run_id}")


# ---------------------------------------------------------- Verlauf

@router.get("/runs", response_class=HTMLResponse)
def runs(request: Request, job: str = ""):
    config = store.load_config()
    return _render(request, "runs.html", runs=runner.list_runs(job or None, 200), job_filter=job,
                   jobs=config.jobs, job_names={j.id: j.name for j in config.jobs})


@router.get("/runs/{run_id}", response_class=HTMLResponse)
def run_detail(request: Request, run_id: int):
    run = runner.get_run(run_id)
    if run is None:
        raise HTTPException(404, "Lauf nicht gefunden")
    job = store.load_config().job(run["job_id"])
    return _render(request, "run.html", run=run, job=job, log=runner.read_log(run))


@router.get("/api/runs/{run_id}")
def api_run(run_id: int):
    run = runner.get_run(run_id)
    if run is None:
        raise HTTPException(404)
    return {
        "status": runner.run_status(run),
        "exit_code": run["exit_code"],
        "duration": _duration(run),
        "log": runner.read_log(run),
    }


@router.post("/runs/{run_id}/stop")
def run_stop(run_id: int):
    if runner.stop_run(run_id):
        return _redirect(f"/runs/{run_id}", msg="Lauf wird abgebrochen …")
    return _redirect(f"/runs/{run_id}", err="Lauf läuft nicht mehr.")


# ------------------------------------------------------ Einstellungen

@router.get("/settings", response_class=HTMLResponse)
def settings(request: Request):
    config = store.load_config()
    keys = sorted(p.name for p in store.SSH_DIR.iterdir() if p.is_file() and p.name != "known_hosts") \
        if store.SSH_DIR.exists() else []
    return _render(request, "settings.html", s=config.settings, errors=[], ssh_keys=keys,
                   key_exists=Path(config.settings.remote_key).is_file(), ssh_dir=store.SSH_DIR)


@router.post("/settings", response_class=HTMLResponse)
async def settings_save(request: Request):
    form = await request.form()
    config = store.load_config()
    try:
        config.settings = store.Settings(**{k: str(v).strip() for k, v in form.items()})
        store.save_config(config)
    except ValidationError as error:
        return _render(request, "settings.html", s=form, errors=_errors(error), ssh_keys=[],
                       key_exists=False, ssh_dir=store.SSH_DIR)
    return _redirect("/settings", msg="Einstellungen gespeichert.")


@router.get("/api/dirs")
def api_dirs(path: str = "/mnt"):
    target = Path(path or "/mnt").resolve()
    if not any(target == Path(r) or Path(r) in target.parents for r in BROWSE_ROOTS):
        target = Path("/mnt")
    try:
        dirs = sorted(p.name for p in target.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError as error:
        return JSONResponse({"path": str(target), "parent": None, "dirs": [], "error": str(error)})
    parent = str(target.parent) if str(target) not in BROWSE_ROOTS else None
    return {"path": str(target), "parent": parent, "dirs": dirs[:500]}


@router.get("/api/cron")
def api_cron(expr: str = ""):
    expr = " ".join(expr.split())
    if not expr:
        return {"valid": True, "next": []}
    try:
        store._check_cron(expr)
    except ValueError as error:
        return {"valid": False, "error": str(error), "next": []}
    return {"valid": True, "next": [_fmt_dt(d) for d in runner.next_fires(expr)]}


# ------------------------------------------------------- Quittungen

@router.get("/receipt", response_class=HTMLResponse)
def receipt_page(request: Request):
    return _render(request, "receipt.html", receipt=store.load_config().receipt.model_dump(),
                   samples=list(preview.SAMPLES))


async def _receipt_from_body(request: Request) -> tuple[store.ReceiptConfig, str]:
    body = await request.json()
    return store.ReceiptConfig(**body.get("receipt", {})), body.get("sample", "local_ok")


@router.post("/api/receipt/preview")
async def receipt_preview(request: Request):
    try:
        receipt, sample = await _receipt_from_body(request)
    except ValidationError as error:
        return JSONResponse({"error": _errors(error)}, status_code=422)
    backup = preview.SAMPLES.get(sample, preview.SAMPLES["local_ok"])
    return preview.render(print_backup_receipt, backup, receipt)


@router.post("/api/receipt/test")
async def receipt_test(request: Request):
    receipt, sample = await _receipt_from_body(request)
    backup = preview.SAMPLES.get(sample, preview.SAMPLES["local_ok"])
    print_receipt(print_backup_receipt, backup, receipt)
    return {"status": "printed"}


@router.post("/api/receipt")
async def receipt_save(request: Request):
    try:
        receipt, _ = await _receipt_from_body(request)
    except ValidationError as error:
        return JSONResponse({"error": _errors(error)}, status_code=422)
    config = store.load_config()
    config.receipt = receipt
    store.save_config(config)
    return {"status": "saved"}


@router.get("/api/info")
def api_info():
    return {"service": "Backup Manager", "status": "online"}
