"""
Startet Backup-Läufe (bash backup.sh / backup_remote.sh), merkt sich den
Verlauf in SQLite und enthält den Zeitplaner (Cron-Ausdrücke pro Job).
"""

import os
import signal
import sqlite3
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from croniter import croniter

import store

SUITE_DIR = Path(os.getenv("BACKUP_SUITE_DIR", "/app/backup-suite"))
DB_FILE = store.DATA_DIR / "runs.db"
RUN_LOG_DIR = store.LOG_DIR / "runs"
TZ = ZoneInfo(os.getenv("TZ", "Europe/Berlin"))

SCRIPTS = {"local": "backup.sh", "remote": "backup_remote.sh"}

_db_lock = threading.Lock()
_running: dict[int, subprocess.Popen] = {}


def now() -> datetime:
    return datetime.now(TZ)


# ------------------------------------------------------------- Verlauf

def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    RUN_LOG_DIR.mkdir(parents=True, exist_ok=True)
    with _db_lock, _db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                mode TEXT NOT NULL,
                dry_run INTEGER NOT NULL,
                trigger TEXT NOT NULL,
                started TEXT NOT NULL,
                finished TEXT,
                exit_code INTEGER,
                log_file TEXT NOT NULL
            )
        """)
        # Läufe, die beim letzten Container-Stopp noch liefen
        conn.execute(
            "UPDATE runs SET finished = ?, exit_code = -1 WHERE finished IS NULL",
            (now().isoformat(timespec="seconds"),),
        )


def start_run(job_id: str, mode: str, dry_run: bool = False, trigger: str = "manuell",
              then: Optional[str] = None) -> int:
    """then: zweiter Modus, der nach erfolgreichem Ende startet."""
    if mode not in SCRIPTS:
        raise ValueError(f"Unbekannter Modus: {mode}")

    job = store.load_config().job(job_id)
    if job is None:
        raise ValueError(f"Job '{job_id}' existiert nicht")
    if mode == "local" and not job.has_local:
        raise ValueError(f"Job '{job_id}' hat kein lokales Backup (keine Quelle)")
    if mode == "remote" and not job.remote_enabled:
        raise ValueError(f"Job '{job_id}' hat kein Remote-Backup")

    with _db_lock, _db() as conn:
        cur = conn.execute(
            "INSERT INTO runs (job_id, mode, dry_run, trigger, started, log_file) VALUES (?,?,?,?,?,?)",
            (job_id, mode, int(dry_run), trigger, now().isoformat(timespec="seconds"), ""),
        )
        run_id = cur.lastrowid
        log_file = RUN_LOG_DIR / f"{run_id}_{job_id}_{mode}.log"
        conn.execute("UPDATE runs SET log_file = ? WHERE id = ?", (str(log_file), run_id))

    args = ["bash", str(SUITE_DIR / SCRIPTS[mode])]
    if dry_run:
        args.append("--dry-run")
    args.append(job_id)

    log = open(log_file, "wb")
    process = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,  # eigene Prozessgruppe -> Abbrechen trifft auch rsync
        env={**os.environ, "BACKUP_CONFIG": str(store.GENERATED_CONFIG)},
    )
    _running[run_id] = process

    def wait():
        code = process.wait()
        log.close()
        with _db_lock, _db() as conn:
            conn.execute(
                "UPDATE runs SET finished = ?, exit_code = ? WHERE id = ?",
                (now().isoformat(timespec="seconds"), code, run_id),
            )
        _running.pop(run_id, None)
        if then and code == 0:
            try:
                start_run(job_id, then, dry_run, trigger)
            except Exception as error:
                print(f"Folgelauf {job_id} ({then}) nicht gestartet: {error}")

    threading.Thread(target=wait, daemon=True).start()
    return run_id


def stop_run(run_id: int) -> bool:
    process = _running.get(run_id)
    if process is None:
        return False
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return False
    return True


def is_running(run_id: int) -> bool:
    return run_id in _running


def get_run(run_id: int) -> Optional[sqlite3.Row]:
    with _db() as conn:
        return conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()


def list_runs(job_id: Optional[str] = None, limit: int = 100) -> list[sqlite3.Row]:
    with _db() as conn:
        if job_id:
            return conn.execute(
                "SELECT * FROM runs WHERE job_id = ? ORDER BY id DESC LIMIT ?", (job_id, limit)
            ).fetchall()
        return conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def last_runs() -> dict[tuple[str, str], sqlite3.Row]:
    """Letzter echter (kein Dry-Run) Lauf je (job_id, mode)."""
    with _db() as conn:
        rows = conn.execute("""
            SELECT * FROM runs WHERE id IN (
                SELECT MAX(id) FROM runs WHERE dry_run = 0 GROUP BY job_id, mode
            )
        """).fetchall()
    return {(r["job_id"], r["mode"]): r for r in rows}


def running_runs() -> list[sqlite3.Row]:
    return [r for r in (get_run(i) for i in list(_running)) if r is not None]


def read_log(run: sqlite3.Row, max_bytes: int = 300_000) -> str:
    path = Path(run["log_file"])
    if not path.exists():
        return "(Log nicht mehr vorhanden - wurde von der Log-Aufbewahrung gelöscht)"
    size = path.stat().st_size
    with open(path, "rb") as f:
        if size > max_bytes:
            f.seek(size - max_bytes)
        data = f.read().decode("utf-8", errors="replace")
    # rsync --progress überschreibt Zeilen mit \r - nur den letzten Stand zeigen
    lines = [line.rsplit("\r", 1)[-1] for line in data.split("\n")]
    text = "\n".join(lines)
    if size > max_bytes:
        text = f"… (nur die letzten {max_bytes // 1000} KB)\n" + text.split("\n", 1)[-1]
    return text


def run_status(run: sqlite3.Row) -> str:
    """ok | failed | running | interrupted"""
    if run["finished"] is None:
        return "running"
    if run["exit_code"] == 0:
        return "ok"
    if run["exit_code"] in (-1, -signal.SIGTERM, 128 + signal.SIGTERM):
        return "interrupted"
    return "failed"


# ----------------------------------------------------------- Zeitplaner

def next_fire(expr: str, after: Optional[datetime] = None) -> Optional[datetime]:
    if not expr:
        return None
    return croniter(expr, after or now()).get_next(datetime)


def next_fires(expr: str, count: int = 3) -> list[datetime]:
    it = croniter(expr, now())
    return [it.get_next(datetime) for _ in range(count)]


def _schedule_items():
    for job in store.load_config().jobs:
        if not job.enabled:
            continue
        if job.has_local and job.local_cron:
            yield job.id, "local", job.local_cron
        if job.remote_enabled and job.remote_cron:
            yield job.id, "remote", job.remote_cron


def missed(expr: str, last_run: Optional[sqlite3.Row], current: datetime) -> bool:
    """War seit dem letzten Lauf ein Termin fällig? Nie gelaufene Jobs zählen nicht."""
    if last_run is None:
        return False
    return next_fire(expr, datetime.fromisoformat(last_run["started"])) <= current


def _scheduler_loop() -> None:
    planned: dict[tuple, tuple[datetime, str]] = {}  # -> (fällig, Auslöser)
    startup = True
    while True:
        try:
            current = now()
            active = set()
            last = last_runs() if startup else {}
            for job_id, mode, expr in _schedule_items():
                key = (job_id, mode, expr)
                active.add(key)
                due, trigger = planned.get(key, (None, ""))
                if due is None:
                    if missed(expr, last.get((job_id, mode)), current):
                        # Kurz warten, bis Platten und Druck-API bereit sind
                        planned[key] = (current + timedelta(minutes=2), "nachgeholt")
                    else:
                        planned[key] = (next_fire(expr, current), "zeitplan")
                elif current >= due:
                    print(f"[Zeitplan] Starte {job_id} ({mode}, {trigger})")
                    try:
                        start_run(job_id, mode, trigger=trigger)
                    except Exception as error:  # Lauf darf den Planer nie stoppen
                        print(f"[Zeitplan] Fehler beim Start von {job_id}: {error}")
                    planned[key] = (next_fire(expr, current), "zeitplan")
            startup = False
            for key in list(planned):
                if key not in active:
                    del planned[key]
        except Exception as error:
            print(f"[Zeitplan] Fehler: {error}")
        time.sleep(15)


def start_scheduler() -> None:
    threading.Thread(target=_scheduler_loop, daemon=True, name="scheduler").start()
