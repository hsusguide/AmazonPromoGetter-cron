#!/usr/bin/env bash
# Filename: run_promo_cycle_v12.sh
# Purpose: Final, complete cron script for the entire data pipeline.
# Version 12: Updated to use the v4 upload script for generated price columns.

# --- Configuration ---
LOG_FILE="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/promo_cycle_log.txt"
CRON_DIR="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
PYTHON_EXEC="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/venv_new/bin/python3"

# Script names for the final upload/dedupe process
UPLOAD_REMOTE_SCRIPT="upload_csv_to_mysql_v4.py" # UPDATED to v4
UPLOAD_LOCAL_SCRIPT="upload_csv_to_localsql_v5.py" # NOTE: This might need a similar update if your local DB schema changes
DEDUPE_DB_SCRIPT="deduplicate_amazon_promos_from_DB.py"

# Define dynamic, timestamped paths for the workflow
TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
FETCHED_HTML_PATH="$CRON_DIR/fetched_promo_page_${TIMESTAMP}.html"
PARSED_CSV_PATH="$CRON_DIR/parsed_promo_page_${TIMESTAMP}.csv"
ASIN_SIGNATURES_CSV_PATH="$CRON_DIR/asin_signatures_${TIMESTAMP}.csv"
DEDUPLICATED_CSV_PATH="$CRON_DIR/deduplicated_promos_${TIMESTAMP}.csv"
PAAPI_ENRICHED_CSV_PATH="$CRON_DIR/paapi_enriched_promos_${TIMESTAMP}.csv"

# --- Helper Function for Logging ---
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$LOG_FILE"
}

# --- Main Script ---
log_message "--- Starting Full Promo Cycle Execution (v12) ---"

# --- Step 1-5: Data Processing Pipeline ---
# (These steps remain the same, condensed for clarity)
log_message "Step 1: Fetching HTML..."
osascript "$CRON_DIR/amazon_promo_cron.scpt"
if [ $? -ne 0 ]; then log_message "ERROR: AppleScript failed."; exit 1; fi
HARDCODED_HTML_PATH="$CRON_DIR/cron_promo_page.html"
if [ ! -s "$HARDCODED_HTML_PATH" ]; then log_message "ERROR: AppleScript did not create HTML file."; exit 1; fi
mv "$HARDCODED_HTML_PATH" "$FETCHED_HTML_PATH"

log_message "Step 2: Parsing HTML..."
"$PYTHON_EXEC" "$CRON_DIR/parse_promo_html_v3.py" --input-file "$FETCHED_HTML_PATH" --output-file "$PARSED_CSV_PATH" >> "$LOG_FILE" 2>&1
if [ $? -ne 0 ]; then log_message "ERROR: HTML parsing failed."; exit 1; fi

log_message "Step 3: Getting ASIN signatures..."
"$PYTHON_EXEC" "$CRON_DIR/get_asin_signatures_v1.py" --input-file "$PARSED_CSV_PATH" --output-file "$ASIN_SIGNATURES_CSV_PATH" >> "$LOG_FILE" 2>&1
if [ $? -ne 0 ]; then log_message "ERROR: ASIN signature scraping failed."; exit 1; fi

log_message "Step 4: Deduplicating CSV..."
"$PYTHON_EXEC" "$CRON_DIR/deduplicate_csv_v2.py" --input-file "$ASIN_SIGNATURES_CSV_PATH" --output-file "$DEDUPLICATED_CSV_PATH" >> "$LOG_FILE" 2>&1
if [ $? -ne 0 ]; then log_message "ERROR: CSV deduplication failed."; exit 1; fi

log_message "Step 5: Enriching with PAAPI data..."
"$PYTHON_EXEC" "$CRON_DIR/paapi_info_v1.py" --input-file "$DEDUPLICATED_CSV_PATH" --output-file "$PAAPI_ENRICHED_CSV_PATH" >> "$LOG_FILE" 2>&1
if [ $? -ne 0 ]; then log_message "ERROR: PAAPI enrichment failed."; exit 1; fi
log_message "Data processing complete. Final file: $PAAPI_ENRICHED_CSV_PATH"

# --- Step 6: Upload to Remote DB ---
log_message "Step 6: Uploading to Remote DB using '$UPLOAD_REMOTE_SCRIPT'..."
"$PYTHON_EXEC" "$CRON_DIR/$UPLOAD_REMOTE_SCRIPT" \
  --csv-file "$PAAPI_ENRICHED_CSV_PATH" \
  --table amazon_promos \
  --unique-key asin_signature \
  --chunk-size 500 >> "$LOG_FILE" 2>&1
UPLOAD_REMOTE_STATUS=$?

if [ $UPLOAD_REMOTE_STATUS -ne 0 ]; then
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
"$PYTHON_EXEC" "$CRON_DIR/$UPLOAD_LOCAL_SCRIPT" \
  --csv-file "$PAAPI_ENRICHED_CSV_PATH" \
  --table amazon_promos \
  --unique-key asin_signature \
  --chunk-size 1000 >> "$LOG_FILE" 2>&1
UPLOAD_LOCAL_STATUS=$?

if [ $UPLOAD_LOCAL_STATUS -ne 0 ]; then
    log_message "ERROR: Local DB upload failed. Skipping local deduplication."
else
    log_message "Step 8: Local upload completed successfully."
    # --- Step 9: Deduplicate Local DB ---
    log_message "Step 9: Deduplicating Local DB..."
    "$PYTHON_EXEC" "$CRON_DIR/$DEDUPE_DB_SCRIPT" --env local >> "$LOG_FILE" 2>&1
    if [ $? -ne 0 ]; then log_message "WARNING: Local DB deduplication failed."; else log_message "Step 9: Local deduplication completed."; fi
fi

log_message "--- Full Promo Cycle Execution (v12) Completed ---"
exit 0
