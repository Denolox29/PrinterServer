#!/bin/bash

# Gemeinsamer Start für backup.sh und backup_remote.sh:
# Argumente prüfen, Job laden, Logs/Lock/Fehler-Bon vorbereiten.
# $1 = "local" oder "remote", danach die Skript-Argumente
start_job() {
    local mode="$1"
    shift

    DRY_RUN=false
    if [ "${1:-}" = "--dry-run" ]; then
        DRY_RUN=true
        shift
    fi

    if [ $# -ne 1 ]; then
        echo "Verwendung: $(basename "$0") [--dry-run] <job>"
        exit 1
    fi

    local job_file="$JOB_DIR/$1.conf"
    if [ ! -f "$job_file" ]; then
        echo "Job '$1' nicht gefunden."
        exit 1
    fi

    # shellcheck source=/dev/null
    source "$job_file"

    if [ "$mode" = "remote" ] && [ "${REMOTE_ENABLED:-false}" != true ]; then
        echo "Remote-Backup ist für Job '$1' deaktiviert (REMOTE_ENABLED)."
        exit 0
    fi

    init_job "$mode"
}

# Wird von backup.sh / backup_remote.sh nach dem Laden des Jobs aufgerufen.
# $1 = "local" oder "remote"
init_job() {
    BACKUP_TYPE="$1"
    RECEIPT_SENT=false
    ERROR_MESSAGE="Unerwarteter Abbruch"

    TIMESTAMP=$(date +%Y%m%d_%H%M%S)
    if [ "$BACKUP_TYPE" = "remote" ]; then
        LOG_FILE="$LOG_DIR/${JOB_ID}_remote_${TIMESTAMP}.log"
        RSYNC_LOG="$LOG_DIR/${JOB_ID}_remote_rsync_${TIMESTAMP}.log"
    else
        LOG_FILE="$LOG_DIR/${JOB_ID}_${TIMESTAMP}.log"
        RSYNC_LOG="$LOG_DIR/${JOB_ID}_rsync_${TIMESTAMP}.log"
    fi

    START_TIMESTAMP=$(date +%s)
    START_DATE=$(date "+%d.%m.%Y %H:%M:%S")

    # Ab hier erzeugt jeder Abbruch (auch durch set -e) einen Fehler-Bon
    trap on_exit EXIT
    # Abbrechen (Weboberfläche, Container-Stopp) soll auch einen Fehler-Bon erzeugen
    trap 'ERROR_MESSAGE="Lauf wurde abgebrochen"; exit 143' TERM INT

    mkdir -p "$LOG_DIR" "$TMP_DIR"
    cleanup_logs

    # Ein Lock pro Job: lokales und Remote-Backup desselben Jobs
    # laufen nie gleichzeitig, und Cron-Läufe überholen sich nicht.
    exec 9>"$TMP_DIR/${JOB_ID}.lock"
    if ! flock -w "$LOCK_WAIT" 9; then
        fail "Job läuft noch (Lock nach ${LOCK_WAIT}s nicht frei)"
    fi
}

run_backup() {
    require_files "$SOURCE" "Quelle"
    require_disk "$DESTINATION" "Ziel"
    require_disk "$SNAPSHOT_DIR" "Ordner für ältere Versionen"
    prepare_backup
    log "========================================"
    log "Backup Suite"
    log "========================================"
    if [ "$DRY_RUN" = true ]; then
        log "*** DRY RUN ***"
    fi
    log "Job        : $JOB_NAME"
    log "Quelle     : $SOURCE"
    log "Ziel       : $DESTINATION"
    log "Starte rsync..."

    RSYNC_EXIT=0
    run_rsync || RSYNC_EXIT=$?
    if [ "$RSYNC_EXIT" -eq 24 ]; then
        log "Hinweis: Einige Dateien wurden während des Laufs gelöscht (rsync 24)."
        RSYNC_EXIT=0
    fi
    if [ "$RSYNC_EXIT" -ne 0 ]; then
        fail "rsync Fehler (Exit-Code: $RSYNC_EXIT)" "$RSYNC_EXIT"
    fi

    log "rsync erfolgreich."
    parse_rsync_stats
    create_snapshot
    cleanup_snapshots
    log_stats
    finish_backup
}

run_remote_backup() {
    require_files "$DESTINATION" "Lokaler Spiegel"
    log "========================================"
    log "Backup Suite"
    log "Remote Backup"
    log "========================================"
    if [ "$DRY_RUN" = true ]; then
        log "*** DRY RUN ***"
    fi
    log "Job        : $JOB_NAME"
    log "Quelle     : $DESTINATION"
    log "Ziel       : $REMOTE_DESTINATION"
    REMOTE_ARGS=(
        -a
        -z
        -h
        --progress
        --stats
        --delete
        --partial
    )
    if [ -n "${REMOTE_BWLIMIT:-}" ]; then
        REMOTE_ARGS+=(--bwlimit="$REMOTE_BWLIMIT")
    fi
    if [ "$DRY_RUN" = true ]; then
        REMOTE_ARGS+=(--dry-run)
    fi

    if [ "${REMOTE_KEEP:-0}" -gt 0 ]; then
        only_newest "$REMOTE_KEEP"
    fi

    log "Prüfe SSH-Verbindung..."
    if ! ssh \
        -i "$REMOTE_KEY" \
        -p "$REMOTE_PORT" \
        -o BatchMode=yes \
        -o ConnectTimeout=10 \
        -o StrictHostKeyChecking=accept-new \
        -o UserKnownHostsFile="$KNOWN_HOSTS" \
        "$REMOTE_USER@$REMOTE_HOST" \
        "exit"; then
        fail "SSH-Verbindung zu $REMOTE_HOST fehlgeschlagen"
    fi

    log "Starte externes Backup..."
    REMOTE_EXIT=0
    rsync \
        "${REMOTE_ARGS[@]}" \
        -e "ssh \
            -i $REMOTE_KEY \
            -p $REMOTE_PORT \
            -o StrictHostKeyChecking=accept-new \
            -o UserKnownHostsFile=$KNOWN_HOSTS" \
        "$DESTINATION/" \
        "$REMOTE_USER@$REMOTE_HOST:$REMOTE_DESTINATION/" \
        | tee "$RSYNC_LOG" | tee -a "$LOG_FILE" \
        || REMOTE_EXIT=$?
    if [ "$REMOTE_EXIT" -eq 24 ]; then
        log "Hinweis: Einige Dateien wurden während des Laufs gelöscht (rsync 24)."
        REMOTE_EXIT=0
    fi
    if [ "$REMOTE_EXIT" -ne 0 ]; then
        fail "Externes Backup fehlgeschlagen (Exit-Code: $REMOTE_EXIT)" "$REMOTE_EXIT"
    fi

    parse_rsync_stats
    log "Externes Backup erfolgreich."
    log_stats
    finish_backup
}

# Nur die $1 neuesten Einträge des Ordners hochladen, ältere verschwinden
# auch auf der Storage Box. Lokal wird nichts gelöscht.
only_newest() {
    local newest name
    mapfile -t newest < <(find "$DESTINATION/" -mindepth 1 -maxdepth 1 -printf '%T@ %f\n' \
        | sort -rn | head -n "$1" | cut -d' ' -f2-)
    if [ "${#newest[@]}" -eq 0 ]; then
        fail "Ordner nicht lesbar: $DESTINATION"
    fi
    for name in "${newest[@]}"; do
        log "Auswahl    : $name"
        # rsync wertet \ nur in Mustern mit Platzhaltern als Escape
        REMOTE_ARGS+=(--include="/$(sed '/[[*?]/s/[[*?\\]/\\&/g' <<< "$name")")
    done
    REMOTE_ARGS+=(--exclude='/*' --delete-excluded)
}

run_rsync() {
    RSYNC_ARGS=(
        -h
        --progress
        --stats
        -r
        -tgo
        -p
        -l
        -D
        --delete-after
        --delete-excluded
    )
    if declare -p EXCLUDES >/dev/null 2>&1; then
        for EXCLUDE in "${EXCLUDES[@]}"; do
            RSYNC_ARGS+=(--exclude="$EXCLUDE")
        done
    fi
    if [ "$DRY_RUN" = true ]; then
        RSYNC_ARGS+=(--dry-run)
    fi
    rsync "${RSYNC_ARGS[@]}" \
        "$SOURCE" \
        "$DESTINATION" | tee "$RSYNC_LOG" | tee -a "$LOG_FILE"
}

create_snapshot() {
    if [ "$DRY_RUN" = true ]; then
        log "Dry-Run: kein Snapshot erstellt."
        return 0
    fi
    local snapshot
    snapshot=$(date +%Y-%m-%d_%H-%M-%S)
    mkdir -p "$SNAPSHOT_DIR/$snapshot"
    cp -al "$DESTINATION/." "$SNAPSHOT_DIR/$snapshot/"
}

cleanup_snapshots() {
    if [ "$DRY_RUN" = true ]; then
        return 0
    fi
    if [ "${SNAPSHOT_CLEANUP:-true}" != true ]; then
        log "WARNUNG: Snapshot-Ordner überschneidet sich mit einem anderen Job, alte Snapshots bleiben liegen."
        return 0
    fi
    # Nur eigene Snapshots anfassen, nie fremde Ordner daneben
    find "$SNAPSHOT_DIR" -mindepth 1 -maxdepth 1 -type d \
        -name '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_[0-9][0-9]-[0-9][0-9]-[0-9][0-9]' -printf '%f\n' \
        | sort \
        | head -n -"$KEEP_SNAPSHOTS" \
        | while read -r SNAPSHOT; do
            rm -rf "${SNAPSHOT_DIR:?}/$SNAPSHOT"
        done
}

cleanup_logs() {
    find "$LOG_DIR" -name '*.log' -type f -mtime +"$LOG_RETENTION_DAYS" -delete
}

parse_rsync_stats() {
    FILES_TOTAL=$(get_stat "Number of files")
    FILES_CREATED=$(get_stat "Number of created files")
    FILES_DELETED=$(get_stat "Number of deleted files")
    FILES_TRANSFERRED=$(get_stat "Number of regular files transferred")
    TOTAL_SIZE=$(get_stat "Total file size")
    TRANSFERRED_SIZE=$(get_stat "Total transferred file size")
}

get_stat() {
    local KEY="$1"
    grep "^$KEY:" "$RSYNC_LOG" \
        | head -n1 \
        | cut -d':' -f2- \
        | sed 's/ bytes//' \
        | xargs
}

log_stats() {
    log "Dateien    : $FILES_TOTAL"
    log "Neu        : $FILES_CREATED"
    log "Gelöscht   : $FILES_DELETED"
    log "Übertragen : $FILES_TRANSFERRED"
    log "Gesamt     : $TOTAL_SIZE"
    log "Kopiert    : $TRANSFERRED_SIZE"
}

finish_backup() {
    update_duration
    log "Backup beendet."
    log "Dauer: $DURATION"
    if ! send_receipt "Erfolgreich"; then
        log "Printer Service nicht erreichbar."
    fi
}

# Bricht den Job ab. Der EXIT-Trap druckt den Fehler-Bon.
# $1 = Meldung, $2 = Exit-Code (Standard 1)
fail() {
    ERROR_MESSAGE="$1"
    log "FEHLER: $1"
    exit "${2:-1}"
}

on_exit() {
    local exit_code=$?
    if [ "$exit_code" -ne 0 ] && [ "$RECEIPT_SENT" = false ]; then
        log "Backup fehlgeschlagen (Exit-Code: $exit_code)."
        update_duration
        if ! send_receipt "Fehlgeschlagen (Exit $exit_code)" "$ERROR_MESSAGE"; then
            log "Printer Service nicht erreichbar."
        fi
    fi
}

log() {
    local MESSAGE="[$(date '+%Y-%m-%d %H:%M:%S')] $1"
    echo "$MESSAGE"
    if [ -n "${LOG_FILE:-}" ] && [ -d "$LOG_DIR" ]; then
        echo "$MESSAGE" >> "$LOG_FILE"
    fi
}

update_duration() {
    END_DATE=$(date "+%d.%m.%Y %H:%M:%S")
    if [ -n "${START_TIMESTAMP:-}" ]; then
        DURATION=$(format_duration $(( $(date +%s) - START_TIMESTAMP )))
    else
        DURATION="00:00:00"
    fi
}

format_duration() {
    local secs=$1
    printf "%02d:%02d:%02d" \
        $((secs/3600)) \
        $(((secs%3600)/60)) \
        $((secs%60))
}

# Ein Ordner ohne eine einzige Datei ist fast immer ein nicht eingehängtes
# Share - rsync --delete würde damit das Ziel leeren.
require_files() {
    if [ ! -e "$1" ]; then
        fail "$2 nicht gefunden: $1"
    fi
    if [ -d "$1" ] && [ -z "$(find "$1/" ! -type d -print -quit)" ]; then
        fail "$2 enthält keine Dateien: $1"
    fi
}

# Ist die Platte nicht eingehängt, liegt der Pfad im RAM von Unraid
# oder im Container selbst.
require_disk() {
    local path="$1"
    while [ ! -e "$path" ]; do
        path=$(dirname "$path")
    done
    case "$(stat -f -c %T "$path")" in
        tmpfs|ramfs|rootfs|overlayfs)
            fail "$2 liegt auf keiner Platte (nicht eingehängt?): $1" ;;
    esac
}

prepare_backup() {
    mkdir -p "$DESTINATION"
    mkdir -p "$SNAPSHOT_DIR"
}

json_escape() {
    local s="${1//\\/\\\\}"
    s="${s//\"/\\\"}"
    printf '%s' "$s"
}

# $1 = Status, $2 = Fehlermeldung (optional)
send_receipt() {
    local status="$1"
    local error="${2:-}"
    local receipt_source receipt_destination

    RECEIPT_SENT=true

    if [ "$DRY_RUN" = true ]; then
        log "Dry-Run: kein Bon gedruckt."
        return 0
    fi

    if [ "$BACKUP_TYPE" = "remote" ]; then
        receipt_source="${DESTINATION:-}"
        receipt_destination="${REMOTE_DESTINATION:-}"
    else
        receipt_source="${SOURCE:-}"
        receipt_destination="${DESTINATION:-}"
    fi

    local payload
    payload=$(printf '{
        "job":"%s",
        "status":"%s",
        "error":"%s",
        "backup_type":"%s",
        "source":"%s",
        "destination":"%s",
        "start":"%s",
        "end":"%s",
        "duration":"%s",
        "files_total":"%s",
        "files_created":"%s",
        "files_deleted":"%s",
        "files_transferred":"%s",
        "total_size":"%s",
        "transferred_size":"%s"
    }' \
        "$(json_escape "$JOB_NAME")" \
        "$(json_escape "$status")" \
        "$(json_escape "$error")" \
        "$BACKUP_TYPE" \
        "$(json_escape "$receipt_source")" \
        "$(json_escape "$receipt_destination")" \
        "${START_DATE:-}" \
        "${END_DATE:-}" \
        "${DURATION:-}" \
        "${FILES_TOTAL:-}" \
        "${FILES_CREATED:-}" \
        "${FILES_DELETED:-}" \
        "${FILES_TRANSFERRED:-}" \
        "${TOTAL_SIZE:-}" \
        "${TRANSFERRED_SIZE:-}")

    curl -sS \
        --fail \
        --max-time 15 \
        -o /dev/null \
        -X POST \
        "$PRINTER_URL/print/backup" \
        -H "Content-Type: application/json" \
        -d "$payload"
}
