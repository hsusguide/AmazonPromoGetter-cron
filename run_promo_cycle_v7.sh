#!/usr/bin/env bash
# Filename: run_promo_cycle_v7.sh
# Purpose: Main cron script to fetch, parse, scrape, get BSR, upload, and deduplicate Amazon promo codes.
# Version 7: Added conditional deduplication steps for remote and local DBs.

# --- Configuration ---
LOG_FILE="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/promo_cycle_log.txt"
CRON_DIR="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
HTML_PATH="$CRON_DIR/cron_promo_page.html"
CSV_PATH="$CRON_DIR/cron_promo_page.csv"             # Initial CSV from parsing HTML
CSV_OUTPUT_DIR="$CRON_DIR/CSV_OUTPUT"                # Directory for scraped CSVs (output of scrape_promos_to_csv_v14.py)
CSV_BSR_OUTPUT_DIR="$CRON_DIR/PAAPI_PRODUCT_DETAILS_OUTPUT" # Directory for BSR-enriched CSVs (output of get_asin_bsr_v2.py)
LOGS_DIR="$CRON_DIR/LOGS"                           # Directory for Python script logs

# Define the Python interpreter path from your venv (ensure this is correct)
PYTHON_EXEC="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/venv_new/bin/python3"
DEDUPLICATION_SCRIPT_NAME="deduplicate_amazon_promos_from_DB.py"

# --- Helper Function for Logging ---
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$LOG_FILE"
}

# --- Main Script ---
log_message "Starting promo cycle execution (v7 - Conditional Deduplication Added)"

# Check if the mounted volume is accessible
if [ ! -d "$CRON_DIR" ]; then
    log_message "ERROR: Volume not mounted or directory '$CRON_DIR' not accessible"
    exit 1
fi

# Create LOGS and CSV_BSR_OUTPUT_DIR directory if it doesn't exist
mkdir -p "$LOGS_DIR"
log_message "Ensured LOGS directory exists at $LOGS_DIR"
mkdir -p "$CSV_BSR_OUTPUT_DIR"
log_message "Ensured CSV_BSR_OUTPUT_DIR directory exists at $CSV_BSR_OUTPUT_DIR"

# 1) Fetch the HTML using AppleScript
log_message "Running AppleScript to fetch HTML (amazon_promo_cron.scpt)"
osascript "$CRON_DIR/amazon_promo_cron.scpt"
SCRIPT_STATUS=$?

if [ $SCRIPT_STATUS -ne 0 ]; then
    log_message "ERROR: AppleScript (amazon_promo_cron.scpt) failed with status $SCRIPT_STATUS. Check $CRON_DIR/applescript_log.txt"
    exit 1
fi
log_message "AppleScript completed."

# 2) Wait for the HTML file to be written and check if it exists
log_message "Waiting for HTML file '$HTML_PATH' to be written (30s)"
sleep 30

if [ ! -f "$HTML_PATH" ]; then
    log_message "ERROR: HTML file not found at '$HTML_PATH' after waiting. Check AppleScript logs."
    exit 1
fi
if [ ! -s "$HTML_PATH" ]; then
    log_message "ERROR: HTML file at '$HTML_PATH' is empty. AppleScript might have failed to fetch content."
    exit 1
fi
log_message "HTML file found and is not empty. Proceeding to parse."

# 3) Parse the fetched HTML to an initial CSV using your venv's python
log_message "Running Python script to parse HTML (parse_promo_html_v2.py)"
"$PYTHON_EXEC" "$CRON_DIR/parse_promo_html_v2.py" >> "$LOG_FILE" 2>&1
PARSE_STATUS=$?

if [ $PARSE_STATUS -ne 0 ]; then
    log_message "ERROR: parse_promo_html_v2.py failed with status $PARSE_STATUS. Check $LOG_FILE for details."
    exit 1
fi
log_message "HTML parsing completed."

# 4) Wait for the initial CSV file and check if it exists and is not empty
log_message "Waiting for initial CSV file '$CSV_PATH' to be written (10s)"
sleep 10

if [ ! -f "$CSV_PATH" ]; then
    log_message "ERROR: Initial CSV file not found at '$CSV_PATH' after waiting. Check parse_promo_html_v2.py logs."
    exit 1
fi
if [ ! -s "$CSV_PATH" ]; then
    log_message "ERROR: Initial CSV file at '$CSV_PATH' is empty. HTML parsing might have failed to extract data."
    # Consider exiting if this CSV is crucial for the next step
    # exit 1
fi
log_message "Initial CSV file found. Proceeding to scrape individual promo URLs."

# 5) Run the scraping script
log_message "Running Python script to scrape promo details (scrape_promos_to_csv_v14.py)"
"$PYTHON_EXEC" "$CRON_DIR/scrape_promos_to_csv_v14.py" >> "$LOG_FILE" 2>&1
SCRAPE_STATUS=$?

if [ $SCRAPE_STATUS -ne 0 ]; then
    log_message "ERROR: scrape_promos_to_csv_v14.py failed with status $SCRAPE_STATUS. Check $LOG_FILE for details."
    exit 1
fi
log_message "Promo detail scraping completed successfully."

# 6) Run get_asin_bsr_v2.py to enrich the scraped CSV with BSR data
log_message "Running Python script to get ASIN BSR (get_asin_bsr_v2.py)"
"$PYTHON_EXEC" "$CRON_DIR/get_asin_bsr_v2.py" >> "$LOG_FILE" 2>&1
GET_BSR_STATUS=$?

if [ $GET_BSR_STATUS -ne 0 ]; then
    log_message "ERROR: get_asin_bsr_v2.py failed with status $GET_BSR_STATUS. Check $LOG_FILE for details."
    exit 1 
fi
log_message "ASIN BSR processing completed."


# 7) Upload the latest BSR-enriched CSV (from CSV_BSR_OUTPUT_DIR)
log_message "Finding latest BSR-enriched CSV in '$CSV_BSR_OUTPUT_DIR/'"
latest_bsr_csv=$(ls -1t "$CSV_BSR_OUTPUT_DIR"/scraped_promos_page_bsr_*.csv 2>/dev/null | head -1)

if [ -z "$latest_bsr_csv" ]; then
    log_message "ERROR: No BSR-enriched CSV files found in '$CSV_BSR_OUTPUT_DIR/' matching 'scraped_promos_page_bsr_*.csv'. Skipping database uploads and deduplication."
else
    log_message "Latest BSR-enriched CSV found: $latest_bsr_csv"

    # --- Remote DB Upload and Deduplication ---
    log_message "Attempting to upload to remote MySQL using upload_csv_to_mysql_v3.py: $latest_bsr_csv"
    "$PYTHON_EXEC" "$CRON_DIR/upload_csv_to_mysql_v3.py" \
      --csv-file "$latest_bsr_csv" \
      --table amazon_promos \
      --unique-key asin_signature \
      --chunk-size 500 >> "$LOG_FILE" 2>&1
    UPLOAD_STATUS_REMOTE=$?

    if [ $UPLOAD_STATUS_REMOTE -ne 0 ]; then
        log_message "ERROR: upload_csv_to_mysql_v3.py (remote) failed with status $UPLOAD_STATUS_REMOTE. Check $LOG_FILE for details. Skipping remote deduplication."
    else
        log_message "Remote upload completed successfully."
        log_message "Running deduplication script for remote DB..."
        "$PYTHON_EXEC" "$CRON_DIR/$DEDUPLICATION_SCRIPT_NAME" --env remote >> "$LOG_FILE" 2>&1
        DEDUPE_REMOTE_STATUS=$?
        if [ $DEDUPE_REMOTE_STATUS -ne 0 ]; then
            log_message "WARNING: $DEDUPLICATION_SCRIPT_NAME --env remote failed with status $DEDUPE_REMOTE_STATUS. Check $LOG_FILE for details."
        else
            log_message "Remote deduplication script completed."
        fi
    fi

    # --- Local DB Upload and Deduplication ---
    log_message "Attempting to upload to local MySQL using upload_csv_to_localsql_v5.py: $latest_bsr_csv"
    "$PYTHON_EXEC" "$CRON_DIR/upload_csv_to_localsql_v5.py" \
      --csv-file "$latest_bsr_csv" \
      --table amazon_promos \
      --unique-key asin_signature \
      --chunk-size 1000 >> "$LOG_FILE" 2>&1
    UPLOAD_STATUS_LOCAL=$?

    if [ $UPLOAD_STATUS_LOCAL -ne 0 ]; then
        log_message "ERROR: upload_csv_to_localsql_v5.py (local) failed with status $UPLOAD_STATUS_LOCAL. Check $LOG_FILE for details. Skipping local deduplication."
    else
        log_message "Local upload completed successfully."
        log_message "Running deduplication script for local DB..."
        "$PYTHON_EXEC" "$CRON_DIR/$DEDUPLICATION_SCRIPT_NAME" --env local >> "$LOG_FILE" 2>&1
        DEDUPE_LOCAL_STATUS=$?
        if [ $DEDUPE_LOCAL_STATUS -ne 0 ]; then
            log_message "WARNING: $DEDUPLICATION_SCRIPT_NAME --env local failed with status $DEDUPE_LOCAL_STATUS. Check $LOG_FILE for details."
        else
            log_message "Local deduplication script completed."
        fi
    fi
fi # End of check for latest_bsr_csv

log_message "Promo cycle execution (v7 - Conditional Deduplication Added) completed."
exit 0
