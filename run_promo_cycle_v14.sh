#!/usr/bin/env bash
# Filename: run_promo_cycle_v14.sh
# Purpose: Final, complete cron script for the entire data pipeline.
# Version 14: Prefixes output filenames with numbers for chronological sorting.

# --- Configuration ---
LOG_FILE="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/promo_cycle_log.txt"
CRON_DIR="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
PYTHON_EXEC="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/venv_new/bin/python3"

# --- NEW: Define a main output directory ---
CYCLE_OUTPUT_DIR="$CRON_DIR/cycle_output"

# Script names for the final upload/dedupe process
UPLOAD_REMOTE_SCRIPT="upload_csv_to_mysql_v4.py"
UPLOAD_LOCAL_SCRIPT="upload_csv_to_localsql_v5.py"
DEDUPE_DB_SCRIPT="deduplicate_amazon_promos_from_DB.py"

# Define the path for the hardcoded output from the AppleScript
HARDCODED_HTML_PATH="$CRON_DIR/cron_promo_page.html"

# --- MODIFIED: All output paths now go into a unique, timestamped run folder ---
TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
RUN_OUTPUT_DIR="$CYCLE_OUTPUT_DIR/$TIMESTAMP" # e.g., .../cycle_output/20250729_072437

# --- REVISED in v14: Added numerical prefixes for chronological sorting ---
FETCHED_HTML_PATH="$RUN_OUTPUT_DIR/01_fetched_promo_page_${TIMESTAMP}.html"
PARSED_CSV_PATH="$RUN_OUTPUT_DIR/02_parsed_promo_page_${TIMESTAMP}.csv"
ASIN_SIGNATURES_CSV_PATH="$RUN_OUTPUT_DIR/03_asin_signatures_${TIMESTAMP}.csv"
DEDUPLICATED_CSV_PATH="$RUN_OUTPUT_DIR/04_deduplicated_promos_${TIMESTAMP}.csv"
PAAPI_ENRICHED_CSV_PATH="$RUN_OUTPUT_DIR/05_paapi_enriched_promos_${TIMESTAMP}.csv"

# --- Helper Function for Logging ---
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$LOG_FILE"
}

# --- Main Script ---
log_message "--- Starting Full Promo Cycle Execution (v14) ---"

# --- NEW: Create the output directory for this specific run ---
log_message "Creating output directory for this run: $RUN_OUTPUT_DIR"
mkdir -p "$RUN_OUTPUT_DIR"
if [ $? -ne 0 ]; then
    log_message "ERROR: Could not create output directory. Halting."
    exit 1
fi

# Clean up any old hardcoded file before starting
if [ -f "$HARDCODED_HTML_PATH" ]; then
    rm "$HARDCODED_HTML_PATH"
fi

# --- Step 1: Fetch HTML ---
log_message "Step 1: Running AppleScript (amazon_promo_cron.scpt)..."
osascript "$CRON_DIR/amazon_promo_cron.scpt"
if [ $? -ne 0 ]; then log_message "ERROR: AppleScript failed."; exit 1; fi
if [ ! -s "$HARDCODED_HTML_PATH" ]; then log_message "ERROR: AppleScript did not create HTML file."; exit 1; fi
mv "$HARDCODED_HTML_PATH" "$FETCHED_HTML_PATH"
log_message "Step 1: Completed. HTML saved to $FETCHED_HTML_PATH"

# --- Step 2: Parse HTML to CSV ---
log_message "Step 2: Parsing HTML (parse_promo_html_v3.py)..."
"$PYTHON_EXEC" "$CRON_DIR/parse_promo_html_v3.py" --input-file "$FETCHED_HTML_PATH" --output-file "$PARSED_CSV_PATH" >> "$LOG_FILE" 2>&1
if [ $? -ne 0 ]; then log_message "ERROR: HTML parsing failed."; exit 1; fi
log_message "Step 2: Completed. Output: $PARSED_CSV_PATH"

# --- Step 3: Scrape ASIN Signatures ---
log_message "Step 3: Getting ASIN signatures (get_asin_signatures_v1.py)..."
"$PYTHON_EXEC" "$CRON_DIR/get_asin_signatures_v1.py" --input-file "$PARSED_CSV_PATH" --output-file "$ASIN_SIGNATURES_CSV_PATH" >> "$LOG_FILE" 2>&1
if [ $? -ne 0 ]; then log_message "ERROR: ASIN signature scraping failed."; exit 1; fi
log_message "Step 3: Completed. Output: $ASIN_SIGNATURES_CSV_PATH"

# --- Step 4: Deduplicate CSV ---
log_message "Step 4: Deduplicating CSV (deduplicate_csv_v2.py)..."
"$PYTHON_EXEC" "$CRON_DIR/deduplicate_csv_v2.py" --input-file "$ASIN_SIGNATURES_CSV_PATH" --output-file "$DEDUPLICATED_CSV_PATH" >> "$LOG_FILE" 2>&1
if [ $? -ne 0 ]; then log_message "ERROR: CSV deduplication failed."; exit 1; fi
log_message "Step 4: Completed. Output: $DEDUPLICATED_CSV_PATH"

# --- Step 5: Enrich with PAAPI Info ---
log_message "Step 5: Enriching with PAAPI data (paapi_info_v1.py)..."
"$PYTHON_EXEC" "$CRON_DIR/paapi_info_v1.py" --input-file "$DEDUPLICATED_CSV_PATH" --output-file "$PAAPI_ENRICHED_CSV_PATH" >> "$LOG_FILE" 2>&1
if [ $? -ne 0 ]; then log_message "ERROR: PAAPI enrichment failed."; exit 1; fi
log_message "Step 5: Completed. Final data file at: $PAAPI_ENRICHED_CSV_PATH"

# --- Step 6: Upload to Remote DB ---
log_message "Step 6: Uploading to Remote DB using '$UPLOAD_REMOTE_SCRIPT'..."
"$PYTHON_EXEC" "$CRON_DIR/$UPLOAD_REMOTE_SCRIPT" --csv-file "$PAAPI_ENRICHED_CSV_PATH" --table amazon_promos --unique-key asin_signature --chunk-size 500 >> "$LOG_FILE" 2>&1
if [ $? -ne 0 ]; then
    log_message "ERROR: Remote DB upload failed. Skipping remote deduplication."
else
    log_message "Step 6: Remote upload completed successfully."
    # --- Step 7: Deduplicate Remote DB ---
    log_message "Step 7: Deduplicating Remote DB..."
    "$PYTHON_EXEC" "$CRON_DIR/$DEDUPE_DB_SCRIPT" --env remote >> "$LOG_FILE" 2>&1
    if [ $? -ne 0 ]; then log_message "WARNING: Remote DB deduplication failed."; else log_message "Step 7: Remote deduplication completed."; fi
fi

# --- Step 8: Upload to Local DB ---
log_message "Step 8: Uploading to Local DB..."
"$PYTHON_EXEC" "$CRON_DIR/$UPLOAD_LOCAL_SCRIPT" --csv-file "$PAAPI_ENRICHED_CSV_PATH" --table amazon_promos --unique-key asin_signature --chunk-size 1000 >> "$LOG_FILE" 2>&1
if [ $? -ne 0 ]; then
    log_message "ERROR: Local DB upload failed. Skipping local deduplication."
else
    log_message "Step 8: Local upload completed successfully."
    # --- Step 9: Deduplicate Local DB ---
    log_message "Step 9: Deduplicating Local DB..."
    "$PYTHON_EXEC" "$CRON_DIR/$DEDUPE_DB_SCRIPT" --env local >> "$LOG_FILE" 2>&1
    if [ $? -ne 0 ]; then log_message "WARNING: Local DB deduplication failed."; else log_message "Step 9: Local deduplication completed."; fi
fi

log_message "--- Full Promo Cycle Execution (v14) Completed ---"
exit 0