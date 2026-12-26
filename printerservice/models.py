from pydantic import BaseModel

class BackupRequest(BaseModel):
    job: str
    status: str

    backup_type: str

    source: str
    destination: str

    start: str
    end: str = ""
    duration: str = ""

    error: str = ""

    files_total: str = ""
    files_created: str = ""
    files_deleted: str = ""
    files_transferred: str = ""

    total_size: str = ""
    transferred_size: str = ""

class TextRequest(BaseModel):
    text: str