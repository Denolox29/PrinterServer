FROM python:3.13-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        libusb-1.0-0 rsync openssh-client curl tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY receiptprinter ./receiptprinter
RUN pip install --no-cache-dir --root-user-action=ignore \
        ./receiptprinter fastapi "uvicorn[standard]" pyusb \
        jinja2 python-multipart croniter

COPY backup-suite/backup.sh backup-suite/backup_remote.sh backup-suite/lib.sh ./backup-suite/
COPY printerservice ./printerservice
WORKDIR /app/printerservice

ENV PRINTER_PORT=usb:0519:0002 \
    DATA_DIR=/data \
    BACKUP_SUITE_DIR=/app/backup-suite \
    TZ=Europe/Berlin \
    PYTHONUNBUFFERED=1

VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
