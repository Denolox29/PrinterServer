#!/bin/bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# In der Weboberfläche zeigt BACKUP_CONFIG auf die erzeugte Konfiguration
source "${BACKUP_CONFIG:-$SCRIPT_DIR/config.sh}"
source "$SCRIPT_DIR/lib.sh"

start_job remote "$@"
run_remote_backup
