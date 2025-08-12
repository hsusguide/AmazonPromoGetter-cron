#!/usr/bin/env bash

# Set log file
LOG_FILE="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/promo_cycle_log.txt"
HTML_PATH="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/cron_promo_page.html"
CSV_PATH="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/cron_promo_page.csv"

# Function to log messages
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" >> "$LOG_FILE"
}

# Start log entry
log_message "Starting promo cycle execution"

# Check if the mounted volume is accessible
if [ ! -d "/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron" ]; then
    log_message "ERROR: Volume not mounted or directory not accessible"
    exit 1
fi

# 1) Fetch the HTML
log_message "Running AppleScript to fetch HTML"
osascript "/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/amazon_promo_cron.scpt"
SCRIPT_STATUS=$?

if [ $SCRIPT_STATUS -ne 0 ]; then
    log_message "ERROR: AppleScript failed with status $SCRIPT_STATUS"
    exit 1
fi

# 2) Wait for write and check if file exists
log_message "Waiting for HTML file to be written"
sleep 30

if [ ! -f "$HTML_PATH" ]; then
    log_message "ERROR: HTML file not found at $HTML_PATH after waiting"
    exit 1
fi

log_message "HTML file found, proceeding to parse"

# 3) Parse using your venv's python
log_message "Running parse_promo_html.py"
"/Volumes/Crucial4T/DanceWithCeech.com/Web Apps/dance-analyzer/env/bin/python3" \
  "/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/parse_promo_html_v2.py"
PARSE_STATUS=$?

if [ $PARSE_STATUS -ne 0 ]; then
    log_message "ERROR: parse_promo_html.py failed with status $PARSE_STATUS"
    exit 1
fi

# 4) Wait 10 seconds and check if CSV exists
log_message "Waiting for CSV file to be written"
sleep 10

if [ ! -f "$CSV_PATH" ]; then
    log_message "ERROR: CSV file not found at $CSV_PATH after waiting"
    exit 1
fi

log_message "CSV file found, proceeding to scrape"

# 5) Run the scrape_promos_to_csv.py script
log_message "Running scrape_promos_to_csv_v5.py"
"/Volumes/Crucial4T/DanceWithCeech.com/Web Apps/dance-analyzer/env/bin/python3" \
  "/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/scrape_promos_to_csv_v5.py"
SCRAPE_STATUS=$?

if [ $SCRAPE_STATUS -ne 0 ]; then
    log_message "ERROR: scrape_promos_to_csv_v5.py failed with status $SCRAPE_STATUS"
    exit 1
fi

log_message "Promo cycle completed successfully"