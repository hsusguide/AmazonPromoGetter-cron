#!/usr/bin/env bash
# Filename: batch_upload_all_csvs_to_local.sh
# Purpose: Uploads all scraped CSV files from CSV_OUTPUT directory to the local amazon_promos table.

# --- Configuration ---
# CRON_DIR should be the directory where this script and upload_csv_to_localsql_v5.py are located.
CRON_DIR="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
CSV_OUTPUT_DIR="$CRON_DIR/CSV_OUTPUT"
LOG_FILE="$CRON_DIR/batch_upload_all_csvs_log.txt"

# Python interpreter path from your venv (ensure this is correct)
PYTHON_EXEC="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/venv_new/bin/python3"


# Path to your Python upload script
UPLOAD_SCRIPT="$CRON_DIR/upload_csv_to_localsql_v5.py"

# Database target table and unique key
DB_TABLE="amazon_promos"
UNIQUE_KEY="asin_signature" # This is the default in your upload_csv_to_localsql_v5.py
CHUNK_SIZE=1000             # Default chunk size from your upload_csv_to_localsql_v5.py

# --- Helper Function for Logging ---
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$LOG_FILE"
}

# --- Main Script ---
log_message "Starting batch upload of all CSVs from $CSV_OUTPUT_DIR to local database table '$DB_TABLE'."

# Check if Python executable exists
if [ ! -f "$PYTHON_EXEC" ]; then
    log_message "ERROR: Python interpreter not found at $PYTHON_EXEC"
    exit 1
fi

# Check if upload script exists
if [ ! -f "$UPLOAD_SCRIPT" ]; then
    log_message "ERROR: Upload script not found at $UPLOAD_SCRIPT"
    exit 1
fi

# Check if CSV_OUTPUT directory exists
if [ ! -d "$CSV_OUTPUT_DIR" ]; then
    log_message "ERROR: CSV_OUTPUT directory not found at $CSV_OUTPUT_DIR"
    exit 1
fi

# Find all CSV files in the CSV_OUTPUT directory
# Using find and a while loop to handle filenames with spaces correctly
find "$CSV_OUTPUT_DIR" -maxdepth 1 -type f -name "scraped_promos_page_v12_*.csv" -print0 | while IFS= read -r -d $'\0' csv_file; do
    if [ -f "$csv_file" ]; then
        log_message "----------------------------------------------------------------"
        log_message "Processing CSV file: $csv_file"

        # Construct the command to run the Python upload script
        # Using the default --unique-key and --chunk-size from your upload_csv_to_localsql_v5.py
        # You can add --dry-run here if you want to test without writing to DB first
        COMMAND_TO_RUN=(
            "$PYTHON_EXEC"
            "$UPLOAD_SCRIPT"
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
            log_message "ERROR: Upload script failed for '$csv_file' with status $UPLOAD_STATUS. Check $LOG_FILE for details."
            # Decide if you want to stop on error or continue with other files
            # To stop on error, uncomment the next line:
            # exit 1 
        else
            log_message "Successfully processed (or attempted) upload for '$csv_file'."
        fi
    else
        log_message "WARNING: Found item that is not a file or no longer exists: $csv_file"
    fi
done

log_message "----------------------------------------------------------------"
log_message "Batch upload process completed."
log_message "Review $LOG_FILE for details of each upload operation."

exit 0
