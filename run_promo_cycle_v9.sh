#!/usr/bin/env bash
# Filename: run_promo_cycle_v9.sh
# Purpose: Main cron script that adds the ASIN signature scraping step.
# Version 9: Added get_asin_signatures_v1.py to the pipeline.

# --- Configuration ---
LOG_FILE="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/promo_cycle_log.txt"
CRON_DIR="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
PYTHON_EXEC="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/venv_new/bin/python3"

# Define the path for the hardcoded output from the AppleScript
HARDCODED_HTML_PATH="$CRON_DIR/cron_promo_page.html"

# Define the dynamic, timestamped paths for our new workflow
TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
FETCHED_HTML_PATH="$CRON_DIR/fetched_promo_page_${TIMESTAMP}.html"
PARSED_CSV_PATH="$CRON_DIR/parsed_promo_page_${TIMESTAMP}.csv"
ASIN_SIGNATURES_CSV_PATH="$CRON_DIR/asin_signatures_${TIMESTAMP}.csv" # New output file

# --- Helper Function for Logging ---
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$LOG_FILE"
}

# --- Main Script ---
log_message "Starting promo cycle execution (v9 - Added ASIN Signature Scraping)"

# Clean up any old hardcoded file before starting
if [ -f "$HARDCODED_HTML_PATH" ]; then
    log_message "Removing old hardcoded file: $HARDCODED_HTML_PATH"
    rm "$HARDCODED_HTML_PATH"
fi

# --- Step 1: Fetch HTML ---
log_message "Step 1: Running AppleScript (amazon_promo_cron.scpt)..."
osascript "$CRON_DIR/amazon_promo_cron.scpt"
SCRIPT_STATUS=$?

if [ $SCRIPT_STATUS -ne 0 ]; then
    log_message "ERROR: AppleScript failed with status $SCRIPT_STATUS."
    exit 1
fi

if [ ! -s "$HARDCODED_HTML_PATH" ]; then
    log_message "ERROR: Expected HTML file '$HARDCODED_HTML_PATH' was not created or is empty. Halting."
    exit 1
fi
log_message "Step 1: AppleScript created hardcoded file successfully."

# Rename the hardcoded file to our new timestamped name
mv "$HARDCODED_HTML_PATH" "$FETCHED_HTML_PATH"
log_message "Renamed hardcoded file to '$FETCHED_HTML_PATH'"

# --- Step 2: Parse HTML to CSV ---
log_message "Step 2: Running Python script to parse HTML (parse_promo_html_v3.py)"
"$PYTHON_EXEC" "$CRON_DIR/parse_promo_html_v3.py" \
  --input-file "$FETCHED_HTML_PATH" \
  --output-file "$PARSED_CSV_PATH" >> "$LOG_FILE" 2>&1
PARSE_STATUS=$?

if [ $PARSE_STATUS -ne 0 ]; then
    log_message "ERROR: parse_promo_html_v3.py failed with status $PARSE_STATUS. Check log for details."
    exit 1
fi
log_message "Step 2: HTML parsing completed. Output at: $PARSED_CSV_PATH"

# --- Step 3: Scrape ASIN Signatures from Parsed CSV ---
log_message "Step 3: Running Python script to get ASIN signatures (get_asin_signatures_v1.py)"
"$PYTHON_EXEC" "$CRON_DIR/get_asin_signatures_v1.py" \
  --input-file "$PARSED_CSV_PATH" \
  --output-file "$ASIN_SIGNATURES_CSV_PATH" >> "$LOG_FILE" 2>&1
ASIN_SCRAPE_STATUS=$?

if [ $ASIN_SCRAPE_STATUS -ne 0 ]; then
    log_message "ERROR: get_asin_signatures_v1.py failed with status $ASIN_SCRAPE_STATUS. Check log for details."
    exit 1
fi
log_message "Step 3: ASIN signature scraping completed. Output at: $ASIN_SIGNATURES_CSV_PATH"


# --- (The rest of the script will be added in the next steps) ---
log_message "Promo cycle execution (v9) will continue in the next phase."

exit 0
