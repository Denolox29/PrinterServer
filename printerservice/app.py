from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from receiptprinter import PrinterUnavailableError

import runner
import store
import web
from models import BackupRequest, TextRequest
from printer_manager import check_printer, get_templates, print_receipt
from receipts.backup import is_failed
from receipts.backup import print_receipt as print_backup_receipt
from receipts.test import print_receipt as print_test_receipt
from receipts.text import print_receipt as print_text_receipt

VERSION = "1.0"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    store.ensure_initialized()
    runner.init_db()
    runner.start_scheduler()
    yield


app = FastAPI(title="Backup Manager", version=VERSION, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=web.BASE_DIR / "static"), name="static")
app.include_router(web.router)


@app.exception_handler(PrinterUnavailableError)
def printer_unavailable(request: Request, error: PrinterUnavailableError):
    return JSONResponse(
        status_code=503,
        content={"status": "error", "detail": f"Drucker nicht erreichbar: {error}"},
    )


# ------------------------------------------------ Druck-API (unverändert)

@app.get("/status")
def status():
    return {
        "printer": "online" if check_printer() else "offline",
        "service": "running",
        "version": VERSION,
    }


@app.get("/templates")
def templates():
    return {"templates": get_templates()}


@app.get("/print/test")
def print_test():
    print_receipt(print_test_receipt)
    return {"status": "printed"}


@app.post("/print/text")
def print_text(request: TextRequest):
    print_receipt(print_text_receipt, request.text)
    return {"status": "printed", "text": request.text}


@app.post("/print/backup")
def print_backup(request: BackupRequest):
    cfg = store.load_config().receipt
    wanted = cfg.print_failure if is_failed(request) else cfg.print_success
    if not wanted:
        return {"status": "skipped"}
    print_receipt(print_backup_receipt, request, cfg)
    return {"status": "printed"}
