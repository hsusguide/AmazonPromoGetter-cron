#!/usr/bin/env bash
# Filename: run_local_archival.sh
# Purpose: Executes the Python script to archive expired promos for the LOCAL database.
# This script is intended to be run by a cron job at a specific interval (e.g., every hour at the 2nd minute).

# --- Configuration ---
# CRON_DIR should be the directory where this script and perform_db_archival.py are located.
CRON_DIR="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
# Log file specific to this archival task for easier debugging and separation of concerns.
# The Python script (perform_db_archival.py) will also create its own more detailed, timestamped log.
ARCHIVAL_SHELL_LOG_FILE="$CRON_DIR/LOGS/run_local_archival_sh_$(date '+%Y%m%d').log" 

# Define the Python interpreter path from your venv (ensure this is correct)
PYTHON_EXEC="/Volumes/Crucial4T/DanceWithCeech.com/Web Apps/dance-analyzer/env/bin/python3"

# Path to your Python archival script
ARCHIVAL_SCRIPT_PYTHON="$CRON_DIR/perform_db_archival.py"

# --- Helper Function for Logging (for this shell script) ---
log_message_shell() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$ARCHIVAL_SHELL_LOG_FILE"
}

# --- Main Script ---
log_message_shell "Starting local DB archival process via run_local_archival.sh."

# Ensure the LOGS directory exists for the Python script's logs
mkdir -p "$CRON_DIR/LOGS"

# Check if Python executable exists
if [ ! -f "$PYTHON_EXEC" ]; then
    log_message_shell "ERROR: Python interpreter not found at $PYTHON_EXEC"
    exit 1
fi

# Check if Python archival script exists
if [ ! -f "$ARCHIVAL_SCRIPT_PYTHON" ]; then
    log_message_shell "ERROR: Python archival script not found at $ARCHIVAL_SCRIPT_PYTHON"
    exit 1
fi

# Perform local database archival using the Python script.
# The Python script (perform_db_archival.py) handles its own detailed logging to a timestamped file.
# We are also logging the call and its exit status here in the shell script's log.
log_message_shell "Executing: $PYTHON_EXEC $ARCHIVAL_SCRIPT_PYTHON --config local"

"$PYTHON_EXEC" "$ARCHIVAL_SCRIPT_PYTHON" --config local >> "$ARCHIVAL_SHELL_LOG_FILE" 2>&1
ARCHIVAL_STATUS_LOCAL=$?

if [ $ARCHIVAL_STATUS_LOCAL -ne 0 ]; then
    log_message_shell "ERROR: Python script perform_db_archival.py --config local failed with status $ARCHIVAL_STATUS_LOCAL."
    log_message_shell "Check $ARCHIVAL_SHELL_LOG_FILE and the specific Python script log (in LOGS/archival_process_local_*.log) for details."
    exit 1 # Exit with error if archival fails
else
    log_message_shell "Python script perform_db_archival.py --config local completed successfully."
fi

log_message_shell "Local DB archival process via run_local_archival.sh finished."
exit 0
