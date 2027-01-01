"""
Konfiguration der Weboberfläche.

Alles liegt in /data/config.json. Bei jedem Speichern werden daraus die
Bash-Dateien für die Backup-Suite erzeugt (/data/generated/...), die Skripte
selbst bleiben unverändert der "Motor".
"""

import os
import re
import shlex
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Literal, Optional

from croniter import croniter
from pydantic import BaseModel, ValidationError, field_validator, model_validator

DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
CONFIG_FILE = DATA_DIR / "config.json"
GENERATED_DIR = DATA_DIR / "generated"
GENERATED_CONFIG = GENERATED_DIR / "config.sh"
GENERATED_JOBS = GENERATED_DIR / "jobs"
IMPORT_DIR = DATA_DIR / "import"
LOG_DIR = DATA_DIR / "logs"
SSH_DIR = DATA_DIR / "ssh"
TMP_DIR = DATA_DIR / "tmp"

# Der Printer-Service läuft im selben Container
INTERNAL_PRINTER_URL = "http://127.0.0.1:8000"

_lock = threading.Lock()


# ---------------------------------------------------------------- Modelle

def _check_cron(value: str) -> str:
    value = " ".join(value.split())
    if value and not croniter.is_valid(value):
        raise ValueError(f"Ungültiger Cron-Ausdruck: '{value}'")
    return value


def _check_abs(value: str, what: str) -> str:
    value = value.strip()
    if value and not value.startswith("/"):
        raise ValueError(f"{what} muss ein absoluter Pfad sein (beginnt mit /)")
    return value


class Job(BaseModel):
    id: str
    name: str
    enabled: bool = True

    # Lokales Backup (optional: Jobs ohne Quelle sind reine Remote-Jobs)
    source: str = ""
    destination: str
    snapshot_dir: str = ""
    keep_snapshots: int = 4
    excludes: list[str] = []
    local_cron: str = ""

    # Remote-Backup: spiegelt "destination" auf die Storage Box
    remote_enabled: bool = False
    remote_destination: str = ""
    remote_bwlimit: Optional[int] = None
    remote_keep: int = 0  # nur die neuesten N Einträge hochladen, 0 = alles
    remote_cron: str = ""

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        v = v.strip()
        if not re.fullmatch(r"[a-z0-9_]{1,40}", v):
            raise ValueError("ID: nur Kleinbuchstaben, Ziffern und _ (max. 40 Zeichen)")
        return v

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name darf nicht leer sein")
        return v

    @field_validator("source")
    @classmethod
    def _source(cls, v: str) -> str:
        return _check_abs(v, "Original-Ordner")

    @field_validator("destination")
    @classmethod
    def _destination(cls, v: str) -> str:
        v = _check_abs(v, "Backup-Ordner")
        if not v:
            raise ValueError("Der Backup-Ordner fehlt")
        if v.rstrip("/") in ("", "/mnt", "/mnt/user", "/mnt/backup", "/data"):
            raise ValueError("Der Backup-Ordner muss ein eigener Unterordner sein, z. B. /mnt/backup/fotos. Alles andere darin würde gelöscht")
        return v

    @field_validator("snapshot_dir")
    @classmethod
    def _snapshot(cls, v: str) -> str:
        return _check_abs(v, "Ordner für ältere Versionen")

    @field_validator("local_cron", "remote_cron")
    @classmethod
    def _cron(cls, v: str) -> str:
        return _check_cron(v)

    @field_validator("excludes")
    @classmethod
    def _excludes(cls, v: list[str]) -> list[str]:
        return [e.strip() for e in v if e.strip()]

    @model_validator(mode="after")
    def _consistency(self):
        if self.source:
            if not self.snapshot_dir:
                raise ValueError("Der Ordner für ältere Versionen fehlt (unter „Erweitert“)")
            if self.keep_snapshots < 1:
                raise ValueError("Mindestens 1 ältere Version behalten")
            src = self.source.rstrip("/") + "/"
            dst = self.destination.rstrip("/") + "/"
            if dst.startswith(src) or src.startswith(dst):
                raise ValueError("Der Original-Ordner und der Backup-Ordner dürfen nicht ineinander liegen")
            snap = self.snapshot_dir.rstrip("/") + "/"
            if snap.startswith(dst):
                raise ValueError("Der Ordner für ältere Versionen darf nicht im Backup-Ordner liegen")
        if self.local_cron and not self.source:
            raise ValueError("Zeitplan für lokales Backup gesetzt, aber keine Quelle angegeben")
        if self.remote_enabled and not self.remote_destination.strip():
            raise ValueError("Der Ordner auf der Storage Box fehlt")
        if self.remote_keep < 0:
            raise ValueError("Die Anzahl der Archive darf nicht negativ sein")
        if self.remote_cron and not self.remote_enabled:
            raise ValueError("Zeitplan für Remote-Backup gesetzt, aber Remote-Backup ist deaktiviert")
        return self

    @property
    def has_local(self) -> bool:
        return bool(self.source)


class Settings(BaseModel):
    remote_user: str = ""
    remote_host: str = ""
    remote_port: int = 23
    remote_key: str = "/data/ssh/unraid.key"
    remote_bwlimit: int = 5000
    log_retention_days: int = 30
    lock_wait: int = 7200


FIELD_LABELS = {
    "start": "Start",
    "end": "Ende",
    "duration": "Dauer",
    "status": "Status",
    "source": "Quelle",
    "destination": "Ziel",
    "files_total": "Dateien gesamt",
    "files_created": "Neu",
    "files_deleted": "Gelöscht",
    "files_transferred": "Übertragen",
    "total_size": "Gesamtgröße",
    "transferred_size": "Kopiert",
}


class ReceiptField(BaseModel):
    key: str
    label: str
    enabled: bool = True
    hide_if_empty: bool = False

    @field_validator("key")
    @classmethod
    def _key(cls, v: str) -> str:
        if v not in FIELD_LABELS:
            raise ValueError(f"Unbekanntes Feld: {v}")
        return v


def _fields(enabled: list[tuple], all_keys=FIELD_LABELS) -> list[ReceiptField]:
    result = [ReceiptField(key=k, label=l, hide_if_empty=h) for k, l, h in enabled]
    used = {f.key for f in result}
    result += [
        ReceiptField(key=k, label=l, enabled=False)
        for k, l in all_keys.items() if k not in used
    ]
    return result


def _default_success_fields():
    # Entspricht dem bisherigen Bon
    return _fields([
        ("start", "Start", False),
        ("duration", "Dauer", False),
        ("status", "Status", False),
        ("files_transferred", "Dateien", True),
        ("files_deleted", "Geloescht", True),
        ("transferred_size", "Daten", True),
    ])


def _default_failure_fields():
    return _fields([
        ("start", "Start", False),
        ("duration", "Dauer", False),
        ("status", "Status", False),
    ])


class ReceiptConfig(BaseModel):
    title_local: str = "Lokales Backup"
    title_remote: str = "Remote Backup"
    show_job_name: bool = True
    failure_banner: str = "FEHLGESCHLAGEN"
    show_error: bool = True
    success_fields: list[ReceiptField] = _default_success_fields()
    failure_fields: list[ReceiptField] = _default_failure_fields()
    footer: str = ""
    feed_lines: int = 0
    cut: Literal["PART", "FULL"] = "PART"
    print_success: bool = True
    print_failure: bool = True

    @field_validator("success_fields", "failure_fields")
    @classmethod
    def _complete(cls, fields: list[ReceiptField]) -> list[ReceiptField]:
        # Jedes Feld genau einmal, fehlende hinten (deaktiviert) anhängen
        seen, result = set(), []
        for f in fields:
            if f.key not in seen:
                seen.add(f.key)
                result.append(f)
        result += [
            ReceiptField(key=k, label=l, enabled=False)
            for k, l in FIELD_LABELS.items() if k not in seen
        ]
        return result

    @field_validator("feed_lines")
    @classmethod
    def _feed(cls, v: int) -> int:
        return max(0, min(v, 10))


class AppConfig(BaseModel):
    settings: Settings = Settings()
    jobs: list[Job] = []
    receipt: ReceiptConfig = ReceiptConfig()

    @model_validator(mode="after")
    def _unique(self):
        ids = [j.id for j in self.jobs]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"Job-ID mehrfach vergeben: {', '.join(sorted(dupes))}")
        return self

    def job(self, job_id: str) -> Optional[Job]:
        return next((j for j in self.jobs if j.id == job_id), None)


def snapshot_conflict(job: Job, jobs: list[Job]) -> Optional[str]:
    """Nicht im Modell geprüft: eine bestehende config.json muss ladbar bleiben."""
    if not job.has_local:
        return None
    snap = Path(os.path.normpath(job.snapshot_dir))
    for other in jobs:
        if other.id == job.id:
            continue
        if other.has_local and snap == Path(os.path.normpath(other.snapshot_dir)):
            return f"„{job.name}“ nutzt denselben Ordner für ältere Versionen wie „{other.name}“"
        if other.has_local and snap.is_relative_to(os.path.normpath(other.destination)):
            return f"Der Ordner für ältere Versionen von „{job.name}“ liegt im Backup-Ordner von „{other.name}“ und würde dort gelöscht"
    return None


# ------------------------------------------------------- Laden/Speichern

def load_config() -> AppConfig:
    if not CONFIG_FILE.exists():
        return AppConfig()
    return AppConfig.model_validate_json(CONFIG_FILE.read_text(encoding="utf-8"))


def save_config(config: AppConfig) -> None:
    config = AppConfig.model_validate(config.model_dump())  # erneut prüfen
    with _lock:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(config.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(CONFIG_FILE)
        generate_bash(config)


def generate_bash(config: AppConfig) -> None:
    q = shlex.quote
    s = config.settings
    header = "# Automatisch erzeugt von der Weboberfläche - Änderungen hier gehen verloren.\n"

    GENERATED_JOBS.mkdir(parents=True, exist_ok=True)

    GENERATED_CONFIG.write_text(header + "\n".join([
        f"PROJECT_ROOT={q(str(DATA_DIR))}",
        f"JOB_DIR={q(str(GENERATED_JOBS))}",
        f"LOG_DIR={q(str(LOG_DIR))}",
        f"TMP_DIR={q(str(TMP_DIR))}",
        f"PRINTER_URL={q(INTERNAL_PRINTER_URL)}",
        f"SSH_DIR={q(str(SSH_DIR))}",
        f"KNOWN_HOSTS={q(str(SSH_DIR / 'known_hosts'))}",
        f"LOG_RETENTION_DAYS={int(s.log_retention_days)}",
        f"LOCK_WAIT={int(s.lock_wait)}",
        f"REMOTE_USER={q(s.remote_user)}",
        f"REMOTE_HOST={q(s.remote_host)}",
        f"REMOTE_PORT={int(s.remote_port)}",
        f"REMOTE_KEY={q(s.remote_key)}",
        f"REMOTE_BWLIMIT={int(s.remote_bwlimit)}",
    ]) + "\n", encoding="utf-8")

    wanted = set()
    for job in config.jobs:
        lines = [
            f"JOB_ID={q(job.id)}",
            f"JOB_NAME={q(job.name)}",
            f"DESTINATION={q(job.destination)}",
        ]
        if job.source:
            lines += [
                f"SOURCE={q(job.source)}",
                f"SNAPSHOT_DIR={q(job.snapshot_dir)}",
                f"KEEP_SNAPSHOTS={int(job.keep_snapshots)}",
            ]
            if snapshot_conflict(job, config.jobs):
                lines.append("SNAPSHOT_CLEANUP=false")
        if job.excludes:
            lines.append("EXCLUDES=(")
            lines += [f"    {q(e)}" for e in job.excludes]
            lines.append(")")
        lines.append(f"REMOTE_ENABLED={'true' if job.remote_enabled else 'false'}")
        if job.remote_enabled:
            lines.append(f"REMOTE_DESTINATION={q(job.remote_destination)}")
            lines.append(f"REMOTE_KEEP={int(job.remote_keep)}")
            if job.remote_bwlimit is not None:
                lines.append(f"REMOTE_BWLIMIT={int(job.remote_bwlimit)}")

        path = GENERATED_JOBS / f"{job.id}.conf"
        path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
        wanted.add(path.name)

    for old in GENERATED_JOBS.glob("*.conf"):
        if old.name not in wanted:
            old.unlink()


# ------------------------------------------------------------- Import

_VARS = [
    "JOB_ID", "JOB_NAME", "SOURCE", "DESTINATION", "SNAPSHOT_DIR",
    "KEEP_SNAPSHOTS", "REMOTE_ENABLED", "REMOTE_DESTINATION", "REMOTE_BWLIMIT",
    "REMOTE_USER", "REMOTE_HOST", "REMOTE_PORT", "REMOTE_KEY",
    "LOG_RETENTION_DAYS", "LOCK_WAIT",
]

_DUMP = r'''
for f in "$@"; do source "$f" >/dev/null 2>&1; done
for v in ''' + " ".join(_VARS) + r'''; do printf '%s=%s\0' "$v" "${!v-}"; done
if declare -p EXCLUDES >/dev/null 2>&1; then
    for e in "${EXCLUDES[@]}"; do printf 'EXCLUDE=%s\0' "$e"; done
fi
'''


def _source(files: list[Path]) -> dict:
    out = subprocess.run(
        ["bash", "-c", _DUMP, "dump", *map(str, files)],
        capture_output=True, check=True, timeout=10,
    ).stdout.decode()
    result: dict = {"EXCLUDES": []}
    for item in filter(None, out.split("\0")):
        key, _, value = item.partition("=")
        if key == "EXCLUDE":
            result["EXCLUDES"].append(value)
        else:
            result[key] = value
    return result


def import_legacy() -> Optional[AppConfig]:
    """Übernimmt eine bestehende backup-suite aus /data/import (einmalig)."""

    jobs_dir = IMPORT_DIR / "jobs"
    if not jobs_dir.is_dir():
        return None

    legacy_config = IMPORT_DIR / "config.sh"
    base = [legacy_config] if legacy_config.exists() else []

    config = AppConfig()
    s = config.settings

    def apply_settings(v: dict) -> None:
        if v.get("REMOTE_USER"):
            s.remote_user = v["REMOTE_USER"]
            s.remote_host = v.get("REMOTE_HOST", "")
            s.remote_port = int(v.get("REMOTE_PORT") or 23)
            if v.get("REMOTE_KEY"):
                s.remote_key = str(SSH_DIR / Path(v["REMOTE_KEY"]).name)
            if v.get("REMOTE_BWLIMIT"):
                s.remote_bwlimit = int(v["REMOTE_BWLIMIT"])
        if v.get("LOG_RETENTION_DAYS"):
            s.log_retention_days = int(v["LOG_RETENTION_DAYS"])
        if v.get("LOCK_WAIT"):
            s.lock_wait = int(v["LOCK_WAIT"])

    if base:
        apply_settings(_source(base))

    for conf in sorted(jobs_dir.glob("*.conf")):
        own = _source([conf])
        if not s.remote_user:
            apply_settings(own)  # alte Job-Dateien mit eigenen Zugangsdaten

        source = own.get("SOURCE", "")
        destination = own.get("DESTINATION", "")
        snapshot_dir = own.get("SNAPSHOT_DIR", "")
        if source and not snapshot_dir:
            snapshot_dir = str(Path(destination).parent / "snapshots")

        bwlimit = own.get("REMOTE_BWLIMIT")
        bwlimit = int(bwlimit) if bwlimit and int(bwlimit) != s.remote_bwlimit else None

        try:
            config.jobs.append(Job(
                id=own.get("JOB_ID") or conf.stem,
                name=own.get("JOB_NAME") or conf.stem,
                source=source,
                destination=destination,
                snapshot_dir=snapshot_dir,
                keep_snapshots=int(own.get("KEEP_SNAPSHOTS") or 4),
                excludes=own["EXCLUDES"],
                remote_enabled=own.get("REMOTE_ENABLED") == "true",
                remote_destination=own.get("REMOTE_DESTINATION", ""),
                remote_bwlimit=bwlimit,
            ))
        except ValidationError as error:
            print(f"Import von {conf.name} übersprungen: {error}")

    ssh_import = IMPORT_DIR / "ssh"
    if ssh_import.is_dir():
        SSH_DIR.mkdir(parents=True, exist_ok=True)
        for file in ssh_import.iterdir():
            target = SSH_DIR / file.name
            if file.is_file() and not target.exists():
                shutil.copy2(file, target)
                target.chmod(0o600)

    return config


def ensure_initialized() -> None:
    for d in (DATA_DIR, LOG_DIR, SSH_DIR, TMP_DIR, GENERATED_JOBS):
        d.mkdir(parents=True, exist_ok=True)

    if not CONFIG_FILE.exists():
        config = import_legacy() or AppConfig()
        save_config(config)
        if config.jobs:
            print(f"{len(config.jobs)} Jobs aus {IMPORT_DIR} übernommen.")
    else:
        # Bash-Dateien immer frisch erzeugen (z. B. nach Image-Update)
        generate_bash(load_config())

    # ssh verweigert Schlüssel, die für andere lesbar sind
    for file in SSH_DIR.iterdir():
        if file.is_file() and file.name != "known_hosts":
            file.chmod(0o600)
