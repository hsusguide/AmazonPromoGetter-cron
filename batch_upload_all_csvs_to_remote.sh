#!/usr/bin/env bash
# Filename: batch_upload_all_csvs_to_remote.sh
# Purpose: Uploads all scraped CSV files from the local CSV_OUTPUT directory 
#          to the REMOTE amazon_promos table using upload_csv_to_mysql_v3.py.

# --- Configuration ---
# CRON_DIR should be the directory where this script and upload_csv_to_mysql_v3.py are located.
CRON_DIR="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
CSV_OUTPUT_DIR="$CRON_DIR/CSV_OUTPUT"
LOG_FILE="$CRON_DIR/batch_upload_all_csvs_remote_log.txt" # Separate log for remote operations

# Python interpreter path from your venv (ensure this is correct)
# PYTHON_EXEC="/Volumes/Crucial4T/DanceWithCeech.com/Web Apps/dance-analyzer/env/bin/python3"
PYTHON_EXEC="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/venv_new/bin/python3"

# Path to your Python upload script for REMOTE DB
UPLOAD_SCRIPT_REMOTE="$CRON_DIR/upload_csv_to_mysql_v3.py"

# Database target table and unique key (should match what upload_csv_to_mysql_v3.py expects)
DB_TABLE="amazon_promos"
UNIQUE_KEY="asin_signature" # Default for upload_csv_to_mysql_v3.py
CHUNK_SIZE=500             # Default for upload_csv_to_mysql_v3.py

# --- Helper Function for Logging ---
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$LOG_FILE"
}

# --- Main Script ---
log_message "Starting batch upload of all CSVs from $CSV_OUTPUT_DIR to REMOTE database table '$DB_TABLE'."
log_message "Ensure your .env or .env.local in $CRON_DIR has the correct DB_HOST, DB_USER, DB_PASSWORD, DB_NAME for the remote database."

# Check if Python executable exists
if [ ! -f "$PYTHON_EXEC" ]; then
    log_message "ERROR: Python interpreter not found at $PYTHON_EXEC"
    exit 1
fi

# Check if remote upload script exists
if [ ! -f "$UPLOAD_SCRIPT_REMOTE" ]; then
    log_message "ERROR: Remote upload script not found at $UPLOAD_SCRIPT_REMOTE"
    exit 1
fi

# Check if CSV_OUTPUT directory exists
if [ ! -d "$CSV_OUTPUT_DIR" ]; then
    log_message "ERROR: CSV_OUTPUT directory not found at $CSV_OUTPUT_DIR"
    exit 1
fi

# Find all CSV files in the CSV_OUTPUT directory
# Using find and a while loop to handle filenames with spaces correctly
find "$CSV_OUTPUT_DIR" -maxdepth 1 -type f -name "scraped_promos_page_*.csv" -print0 | while IFS= read -r -d $'\0' csv_file; do
    if [ -f "$csv_file" ]; then
        log_message "----------------------------------------------------------------"
        log_message "Processing CSV file for remote upload: $csv_file"

        COMMAND_TO_RUN=(
            "$PYTHON_EXEC"
            "$UPLOAD_SCRIPT_REMOTE"
            --csv-file "$csv_file"
            --table "$DB_TABLE"
            --unique-key "$UNIQUE_KEY"
            --chunk-size "$CHUNK_SIZE"
            # Add --dry-run here for testing if needed:
            # --dry-run 
        )

        log_message "Executing: ${COMMAND_TO_RUN[*]}"

        # Execute the command and append its output (stdout and stderr) to the main log file
        "${COMMAND_TO_RUN[@]}" >> "$LOG_FILE" 2>&1
        UPLOAD_STATUS=$?

        if [ $UPLOAD_STATUS -ne 0 ]; then
            log_message "ERROR: Remote upload script failed for '$csv_file' with status $UPLOAD_STATUS. Check $LOG_FILE for details."
            # Decide if you want to stop on error or continue with other files
            # To stop on error, uncomment the next line:
            # exit 1 
        else
            log_message "Successfully processed (or attempted) remote upload for '$csv_file'."
        fi
    else
        log_message "WARNING: Found item that is not a file or no longer exists: $csv_file"
    fi
done

log_message "----------------------------------------------------------------"
log_message "Batch remote upload process completed."
log_message "Review $LOG_FILE for details of each upload operation."

exit 0
