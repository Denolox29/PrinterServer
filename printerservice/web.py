"""Weboberfläche: Übersicht, Backups, Verlauf, Einstellungen, Bon."""

import re
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Body, Form, HTTPException, Request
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


STEP_LABEL = {"local": "Backup-Platte", "remote": "Storage Box"}
STATE_LABEL = {"ok": "Erfolgreich", "failed": "Fehlgeschlagen", "running": "Läuft gerade",
               "interrupted": "Abgebrochen", "never": "Noch nie gelaufen"}
WEEKDAYS = ["Sonntags", "Montags", "Dienstags", "Mittwochs", "Donnerstags", "Freitags", "Samstags", "Sonntags"]


def _describe_cron(expr: str) -> str:
    if not expr:
        return "Nur manuell"
    match = re.fullmatch(r"(\d+) (\d+) (\*|\*/\d+|\d+) \* (\*|[0-7])", expr)
    if match:
        minute, hour, day, weekday = match.groups()
        at = f"um {int(hour):02d}:{int(minute):02d}"
        if day == "*":
            return f"Täglich {at}" if weekday == "*" else f"{WEEKDAYS[int(weekday)]} {at}"
        if weekday == "*":
            return f"Alle {day[2:]} Tage {at}" if day.startswith("*/") else f"Am {day}. jedes Monats {at}"
    return "Nach eigenem Zeitplan"


# Gespeichert wird in KiB/s (rsync --bwlimit), angezeigt in Mbit/s
def _to_mbit(kib: int | None) -> str:
    if kib is None:
        return ""
    mbit = kib * 1024 * 8 / 1_000_000
    return f"{round(mbit, 1 if mbit >= 1 else 2):g}"


def _from_mbit(text: str) -> int | None:
    text = text.strip().replace(",", ".")
    if not text:
        return None
    try:
        mbit = float(text)
    except ValueError:
        mbit = -1
    if not 0 <= mbit <= 100_000:
        raise ValueError("Upload-Begrenzung: Gib eine Zahl in Mbit/s ein, z. B. 40 (0 = unbegrenzt)")
    # Aufrunden auf 1, sonst würde ein sehr kleiner Wert zu "unbegrenzt"
    return max(1, round(mbit * 1_000_000 / 8 / 1024)) if mbit else 0


# Meldung aus dem Backup-Skript -> was man tun kann
HELP = {
    "enthält keine Dateien": "Zum Schutz wurde nichts gelöscht. Prüfe, ob das Share eingehängt ist und der Ordner stimmt.",
    "nicht gefunden": "Prüfe, ob der Ordner noch existiert und im Docker-Template freigegeben ist.",
    "nicht eingehängt": "Prüfe in Unraid, ob die Backup-Platte angeschlossen und eingehängt ist, und starte das Backup dann neu.",
    "SSH-Verbindung": "Prüfe unter „Einstellungen“ die Zugangsdaten und den SSH-Schlüssel der Storage Box.",
    "läuft noch": "Warte, bis der andere Lauf fertig ist, und starte das Backup dann neu.",
}


def _problem(run) -> dict | None:
    state = runner.run_status(run)
    if state == "interrupted":
        return {"text": "Der Lauf wurde abgebrochen, bevor er fertig war.", "help": "Starte das Backup einfach neu."}
    if state != "failed":
        return None
    found = re.findall(r"FEHLER: (.+)", runner.read_log(run))
    text = found[-1] if found else f"Unerwarteter Fehler (Code {run['exit_code']})"
    return {"text": text, "help": next((h for k, h in HELP.items() if k in text), "Mehr dazu steht im Protokoll des Laufs.")}


def _job_view(job: store.Job, last: dict) -> dict:
    """Ein Backup mit seinen Schritten, wie es Übersicht und Detailseite zeigen."""
    steps = []
    for mode, active, cron in (("local", job.has_local, job.local_cron),
                               ("remote", job.remote_enabled, job.remote_cron)):
        if active:
            run = last.get((job.id, mode))
            steps.append({
                "mode": mode, "cron": cron, "last": run,
                "state": runner.run_status(run) if run else "never",
                "next": runner.next_fire(cron) if cron and job.enabled else None,
                "problem": _problem(run) if run else None,
            })
    return {"job": job, "steps": steps, "running": next((s["last"] for s in steps if s["state"] == "running"), None)}


def _headline(views: list[dict]) -> tuple[str, str]:
    """(Zustand, Satz) für die Übersicht. Pausierte Backups zählen nicht mit."""
    views = [v for v in views if v["job"].enabled]
    states = [{s["state"] for s in v["steps"]} for v in views]
    bad = sum(bool(s & {"failed", "interrupted"}) for s in states)
    if bad:
        return "failed", "Ein Backup ist nicht durchgelaufen" if bad == 1 else f"{bad} Backups sind nicht durchgelaufen"
    if any("running" in s for s in states):
        return "running", "Gerade wird gesichert"
    never = sum("never" in s for s in states)
    if never:
        return "never", "Ein Backup ist noch nicht vollständig gelaufen" if never == 1 \
            else f"{never} Backups sind noch nicht vollständig gelaufen"
    return ("ok", "Alle Backups waren erfolgreich") if views else ("never", "Alle Backups sind pausiert")


templates.env.filters["dt"] = _fmt_dt
templates.env.filters["cron"] = _describe_cron
templates.env.filters["mbit"] = _to_mbit
templates.env.globals["run_status"] = runner.run_status
templates.env.globals["duration"] = _duration
templates.env.globals["STEP_LABEL"] = STEP_LABEL
templates.env.globals["STATE_LABEL"] = STATE_LABEL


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
    views = [_job_view(job, last) for job in config.jobs]
    upcoming = [(s["next"], v["job"].name) for v in views for s in v["steps"] if s["next"]]
    return _render(
        request, "index.html",
        views=views,
        headline=_headline(views),
        upcoming=min(upcoming, default=None),
        conflicts=[c for c in (store.snapshot_conflict(j, config.jobs) for j in config.jobs) if c],
        missing_settings=not config.settings.remote_host and any(j.remote_enabled for j in config.jobs),
    )


@router.get("/api/printer")
def api_printer():
    return {"online": check_printer()}


# ------------------------------------------------------------- Jobs

def _job_form_values(job: store.Job | None) -> dict:
    if job is None:
        return {
            "kind": "local", "id": "", "name": "", "enabled": True, "source": "", "destination": "",
            "snapshot_dir": "", "keep_snapshots": 4, "excludes": "", "local_cron": "0 1 * * *",
            "remote_enabled": False, "remote_destination": "", "remote_mbit": "", "remote_keep": 0,
            "remote_cron": "0 3 * * *",
        }
    values = job.model_dump()
    values["kind"] = "local" if job.has_local else "remote"
    values["excludes"] = "\n".join(job.excludes)
    values["remote_mbit"] = _to_mbit(job.remote_bwlimit)
    return values


@router.get("/jobs/new", response_class=HTMLResponse)
def job_new(request: Request):
    return _render(request, "job_edit.html", values=_job_form_values(None), original_id="", errors=[],
                   settings=store.load_config().settings)


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_detail(request: Request, job_id: str):
    job = store.load_config().job(job_id)
    if job is None:
        raise HTTPException(404, "Backup nicht gefunden")
    return _render(request, "job.html", view=_job_view(job, runner.last_runs()), runs=runner.list_runs(job_id, 5))


@router.get("/jobs/{job_id}/edit", response_class=HTMLResponse)
def job_edit(request: Request, job_id: str):
    config = store.load_config()
    job = config.job(job_id)
    if job is None:
        raise HTTPException(404, "Backup nicht gefunden")
    return _render(request, "job_edit.html", values=_job_form_values(job), original_id=job_id, errors=[],
                   settings=config.settings)


@router.post("/jobs/save", response_class=HTMLResponse)
async def job_save(request: Request):
    form = await request.form()
    original_id = str(form.get("original_id", ""))
    values = {
        "kind": "remote" if form.get("kind") == "remote" else "local",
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
        "remote_mbit": str(form.get("remote_mbit", "")).strip(),
        "remote_keep": str(form.get("remote_keep", "0")).strip() or "0",
        "remote_cron": str(form.get("remote_cron", "")),
    }
    # Im Formular ausgeblendete Felder dürfen keine unsichtbaren Fehler auslösen
    if values["kind"] == "remote":
        values.update(source="", local_cron="", remote_enabled=True)
    if not values["remote_enabled"]:
        values["remote_cron"] = ""

    config = store.load_config()
    errors: list[str] = []
    try:
        if values["kind"] == "local" and not values["source"]:
            raise ValueError("Wähle den Ordner, der gesichert werden soll")
        job = store.Job(**{
            **values,
            "excludes": values["excludes"].splitlines(),
            "remote_bwlimit": _from_mbit(values["remote_mbit"]),
        })
        if job.id != original_id and config.job(job.id):
            raise ValueError(f"Es gibt bereits ein Backup mit der Kennung '{job.id}'")
        jobs = [j for j in config.jobs if j.id != original_id] if original_id else list(config.jobs)
        if original_id:
            index = next((i for i, j in enumerate(config.jobs) if j.id == original_id), len(jobs))
            jobs.insert(index, job)
        else:
            jobs.append(job)
        # Beide Richtungen: der geänderte Job kann auch einen anderen stören
        for j in jobs:
            conflict = store.snapshot_conflict(j, jobs if j is job else [job])
            if conflict:
                raise ValueError(conflict)
        config.jobs = jobs
        store.save_config(config)
    except ValidationError as error:
        errors = _errors(error)
    except ValueError as error:
        errors = [str(error)]

    if errors:
        return _render(request, "job_edit.html", values=values, original_id=original_id, errors=errors,
                       settings=config.settings)

    msg = f"„{job.name}“ gespeichert."
    if job.source and not Path(job.source).exists():
        msg += f" Achtung: {job.source} wurde nicht gefunden. Prüfe, ob der Ordner im Docker-Template freigegeben ist."
    return _redirect(f"/jobs/{job.id}", msg=msg)


@router.post("/jobs/{job_id}/delete")
def job_delete(job_id: str):
    config = store.load_config()
    config.jobs = [j for j in config.jobs if j.id != job_id]
    store.save_config(config)
    return _redirect("/", msg="Backup gelöscht. Bereits gesicherte Dateien bleiben erhalten.")


@router.post("/jobs/{job_id}/run")
def job_run(job_id: str, mode: str = Form(...), dry_run: str = Form("0")):
    then = None
    job = store.load_config().job(job_id)
    if mode == "all" and job:
        mode = "local" if job.has_local else "remote"
        then = "remote" if job.has_local and job.remote_enabled else None
    try:
        run_id = runner.start_run(job_id, mode, dry_run=dry_run == "1", then=then)
    except ValueError as error:
        return _redirect("/", err=str(error))
    return _redirect(f"/runs/{run_id}" if dry_run == "1" else f"/jobs/{job_id}")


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
    log = runner.read_log(run)
    # Kennzahlen, die das Skript am Ende ins Log schreibt
    stats = {label: found[-1] for label, key in (
        ("Dateien kopiert", "Übertragen"), ("Davon neu", "Neu"), ("Dateien gelöscht", "Gelöscht"),
        ("Datenmenge kopiert", "Kopiert"), ("Gesamtgröße", "Gesamt"),
    ) if (found := re.findall(rf"^\[[^\]]+\] {key} *: ([^(\n]+)", log, re.M))}
    return _render(request, "run.html", run=run, job=job, log=log, stats=stats, problem=_problem(run))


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
        return _redirect(f"/runs/{run_id}", msg="Der Lauf wird abgebrochen.")
    return _redirect(f"/runs/{run_id}", err="Der Lauf ist schon beendet.")


# ------------------------------------------------------ Einstellungen

@router.get("/settings", response_class=HTMLResponse)
def settings(request: Request):
    config = store.load_config()
    keys = sorted(p.name for p in store.SSH_DIR.iterdir() if p.is_file() and p.name != "known_hosts") \
        if store.SSH_DIR.exists() else []
    return _render(request, "settings.html", s=config.settings, mbit=_to_mbit(config.settings.remote_bwlimit), errors=[], ssh_keys=keys,
                   key_exists=Path(config.settings.remote_key).is_file(), ssh_dir=store.SSH_DIR)


@router.post("/settings", response_class=HTMLResponse)
async def settings_save(request: Request):
    form = await request.form()
    config = store.load_config()
    try:
        values = {k: str(v).strip() for k, v in form.items()}
        limit = _from_mbit(values.pop("remote_mbit", ""))
        if limit is not None:
            values["remote_bwlimit"] = limit
        config.settings = store.Settings(**values)
        store.save_config(config)
    except ValueError as error:  # schließt ValidationError ein
        errors = _errors(error) if isinstance(error, ValidationError) else [str(error)]
        return _render(request, "settings.html", s=form, mbit=form.get("remote_mbit", ""), errors=errors, ssh_keys=[],
                       key_exists=False, ssh_dir=store.SSH_DIR)
    return _redirect("/settings", msg="Einstellungen gespeichert.")


@router.get("/api/dirs")
def api_dirs(path: str = "/mnt"):
    target = Path(path or "/mnt").resolve()
    if not any(target == Path(r) or Path(r) in target.parents for r in BROWSE_ROOTS):
        target = Path("/mnt")
    while not target.is_dir():  # z. B. vorgeschlagener, noch nicht angelegter Ordner
        target = target.parent
    try:
        dirs = sorted(p.name for p in target.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError as error:
        return JSONResponse({"path": str(target), "parent": None, "dirs": [], "error": str(error)})
    parent = str(target.parent) if str(target) not in BROWSE_ROOTS else None
    return {"path": str(target), "parent": parent, "dirs": dirs[:500]}


@router.post("/api/dirs")
def api_dirs_create(path: str = Body(...), name: str = Body(...)):
    name = name.strip()
    if not name or "/" in name or "\0" in name or name.startswith("."):
        return JSONResponse({"error": "Der Name darf nicht leer sein, kein / enthalten und nicht mit einem Punkt beginnen"}, 422)
    parent = Path(path).resolve()
    if not any(parent == Path(r) or Path(r) in parent.parents for r in BROWSE_ROOTS):
        return JSONResponse({"error": "Hier kann kein Ordner angelegt werden"}, 422)
    try:
        (parent / name).mkdir()
    except FileExistsError:
        return JSONResponse({"error": "Diesen Ordner gibt es schon"}, 422)
    except OSError as error:
        return JSONResponse({"error": f"Ordner konnte nicht angelegt werden: {error.strerror}"}, 422)
    return {"path": str(parent / name)}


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
