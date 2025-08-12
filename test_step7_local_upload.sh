#!/usr/bin/env bash
# Filename: test_step7_local_upload.sh
# Purpose: Isolated cron job to test upload_csv_to_localsql_v4.py
# Modification: Dynamically selects the latest scraped CSV file.

CRON_DIR="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
TEST_LOG_FILE="$CRON_DIR/test_step7_local_upload_log.txt"
PYTHON_EXEC="/Volumes/Crucial4T/DanceWithCeech.com/Web Apps/dance-analyzer/env/bin/python3"
PYTHON_SCRIPT="$CRON_DIR/upload_csv_to_localsql_v4.py"
CSV_OUTPUT_DIR="$CRON_DIR/CSV_OUTPUT"

# Function to log messages for this test script
log_test_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$TEST_LOG_FILE"
}

# Start log entry for the test
log_test_message "Starting Step 7 (local MySQL upload) test cron job."
log_test_message "Using Python: $PYTHON_EXEC"
log_test_message "Python script: $PYTHON_SCRIPT"
log_test_message "Target table: amazon_promos"

# --- Dynamically select the latest CSV file ---
log_test_message "Attempting to find the latest scraped CSV file in $CSV_OUTPUT_DIR..."

# ls -t sorts by modification time (newest first).
# 2>/dev/null suppresses errors if no files match the pattern.
# head -1 gets the first file in the list (the newest).
latest_csv_path_found=$(ls -t "$CSV_OUTPUT_DIR"/scraped_promos_page_*.csv 2>/dev/null | head -1)

if [ -n "$latest_csv_path_found" ] && [ -f "$latest_csv_path_found" ]; then
    CSV_TO_UPLOAD="$latest_csv_path_found"
    log_test_message "Successfully found latest CSV: $CSV_TO_UPLOAD"
else
    log_test_message "TEST_ERROR: No CSV file found in '$CSV_OUTPUT_DIR/' matching 'scraped_promos_page_*.csv', or the found path is not a file."
    log_test_message "Current time: $(date)"
    log_test_message "Listing contents of $CSV_OUTPUT_DIR (if directory exists):"
    if [ -d "$CSV_OUTPUT_DIR" ]; then
        ls -la "$CSV_OUTPUT_DIR" >> "$TEST_LOG_FILE" 2>&1
    else
        log_test_message "$CSV_OUTPUT_DIR does not exist."
    fi
    exit 1
fi

# Environment Sanity Checks (Optional but helpful)
log_test_message "Current User: $(whoami)"
log_test_message "Current PATH: $PATH" # PATH available to cron
log_test_message "Checking .env files (existence only for security):"
[ -f "$CRON_DIR/.env.local" ] && log_test_message "Found: $CRON_DIR/.env.local" || log_test_message "NOT Found: $CRON_DIR/.env.local"
[ -f "$CRON_DIR/.env" ] && log_test_message "Found: $CRON_DIR/.env" || log_test_message "NOT Found: $CRON_DIR/.env"

# At this point, CSV_TO_UPLOAD is set and verified to exist if we haven't exited.
log_test_message "CSV file for upload: $CSV_TO_UPLOAD"

# Execute the Python script
log_test_message "Executing $PYTHON_SCRIPT..."
"$PYTHON_EXEC" "$PYTHON_SCRIPT" \
  --csv-file "$CSV_TO_UPLOAD" \
  --table amazon_promos \
  --chunk-size 1000 >> "$TEST_LOG_FILE" 2>&1 # Append both stdout and stderr to the test log
UPLOAD_STATUS=$?

if [ $UPLOAD_STATUS -ne 0 ]; then
    log_test_message "TEST_ERROR: $PYTHON_SCRIPT failed with status $UPLOAD_STATUS."
else
    log_test_message "TEST_SUCCESS: $PYTHON_SCRIPT completed. Exit status $UPLOAD_STATUS."
fi

log_test_message "Step 7 (local MySQL upload) test cron job finished."
exit 0