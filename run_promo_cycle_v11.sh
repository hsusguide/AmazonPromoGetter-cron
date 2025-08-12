#!/usr/bin/env bash
# Filename: run_promo_cycle_v11.sh
# Purpose: Main cron script that adds the PAAPI enrichment step.
# Version 11: Added paapi_info_v1.py to enrich the clean data.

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
ASIN_SIGNATURES_CSV_PATH="$CRON_DIR/asin_signatures_${TIMESTAMP}.csv"
DEDUPLICATED_CSV_PATH="$CRON_DIR/deduplicated_promos_${TIMESTAMP}.csv"
PAAPI_ENRICHED_CSV_PATH="$CRON_DIR/paapi_enriched_promos_${TIMESTAMP}.csv" # New final output file

# --- Helper Function for Logging ---
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$LOG_FILE"
}

# --- Main Script ---
log_message "Starting promo cycle execution (v11 - Added PAAPI Enrichment)"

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

# --- Step 4: Deduplicate the Scraped CSV ---
log_message "Step 4: Running Python script to deduplicate CSV (deduplicate_csv_v2.py)"
"$PYTHON_EXEC" "$CRON_DIR/deduplicate_csv_v2.py" \
  --input-file "$ASIN_SIGNATURES_CSV_PATH" \
  --output-file "$DEDUPLICATED_CSV_PATH" >> "$LOG_FILE" 2>&1
DEDUPE_STATUS=$?

if [ $DEDUPE_STATUS -ne 0 ]; then
    log_message "ERROR: deduplicate_csv_v2.py failed with status $DEDUPE_STATUS. Check log for details."
    exit 1
fi
log_message "Step 4: CSV deduplication completed. Output at: $DEDUPLICATED_CSV_PATH"

# --- Step 5: Enrich Deduplicated CSV with PAAPI Info ---
log_message "Step 5: Running Python script to enrich with PAAPI data (paapi_info_v1.py)"
"$PYTHON_EXEC" "$CRON_DIR/paapi_info_v1.py" \
  --input-file "$DEDUPLICATED_CSV_PATH" \
  --output-file "$PAAPI_ENRICHED_CSV_PATH" >> "$LOG_FILE" 2>&1
PAAPI_STATUS=$?

if [ $PAAPI_STATUS -ne 0 ]; then
    log_message "ERROR: paapi_info_v1.py failed with status $PAAPI_STATUS. Check log for details."
    exit 1
fi
log_message "Step 5: PAAPI data enrichment completed. Final data file at: $PAAPI_ENRICHED_CSV_PATH"


# --- (Next step will be database upload) ---
log_message "Data processing pipeline complete. Ready for database upload."

exit 0
