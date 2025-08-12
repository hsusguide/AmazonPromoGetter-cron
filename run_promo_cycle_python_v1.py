#!/usr/bin/env python3
# Filename: run_promo_cycle_python_v1.py
# Purpose: Main cron script to fetch, parse, scrape, and upload Amazon promo codes.
# Python version of run_promo_cycle_v5.sh

import os
import sys
import subprocess
import logging
from datetime import datetime
import time
import glob

# --- Configuration ---
LOG_FILE = "/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/promo_cycle_log.txt"
CRON_DIR = "/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
HTML_PATH = os.path.join(CRON_DIR, "cron_promo_page.html")
CSV_PATH = os.path.join(CRON_DIR, "cron_promo_page.csv")  # Initial CSV from parsing HTML
CSV_OUTPUT_DIR = os.path.join(CRON_DIR, "CSV_OUTPUT")    # Directory for scraped CSVs
LOGS_DIR = os.path.join(CRON_DIR, "LOGS")               # Directory for Python script logs

# Define the Python interpreter path from your venv (ensure this is correct)
PYTHON_EXEC = "/Volumes/Crucial4T/DanceWithCeech.com/Web Apps/dance-analyzer/env/bin/python3"

# Define script names (as per the original shell script)
APPLESCRIPT_NAME = "amazon_promo_cron.scpt"
HTML_PARSER_SCRIPT = "parse_promo_html_v2.py"
PROMO_SCRAPER_SCRIPT = "scrape_promos_to_csv_v11.py" # User might update this to ...asin_only_v1.py
REMOTE_DB_UPLOAD_SCRIPT = "upload_csv_to_mysql_v3.py"
LOCAL_DB_UPLOAD_SCRIPT = "upload_csv_to_localsql_v5.py"

# --- Logging Setup ---
# Ensure the directory for the log file exists
os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    handlers=[
        logging.FileHandler(LOG_FILE, mode='a'), # Append to log file
        logging.StreamHandler(sys.stdout)       # Output to console
    ]
)

def log_message(message, level=logging.INFO):
    if level == logging.ERROR:
        logging.error(message)
    elif level == logging.WARNING:
        logging.warning(message)
    else:
        logging.info(message)

# --- Helper Functions ---
def run_external_command(command_parts, script_name_for_log, append_output_to_log=True):
    log_message(f"Running: {' '.join(command_parts)}")
    try:
        # To replicate '>> "$LOG_FILE" 2>&1' behavior for subprocesses,
        # we can open the log file in append mode and pass its handle.
        if append_output_to_log:
            with open(LOG_FILE, 'a', encoding='utf-8') as lf:
                # Add a header to the log file for this specific command's output
                lf.write(f"\n--- Output from: {script_name_for_log} ---\n")
                process = subprocess.run(command_parts, 
                                         stdout=lf, 
                                         stderr=subprocess.STDOUT, # Redirect stderr to stdout (which goes to lf)
                                         check=False) # We check returncode manually
                lf.write(f"--- End output from: {script_name_for_log} ---\n")
        else:
            process = subprocess.run(command_parts, 
                                     capture_output=True, 
                                     text=True, 
                                     check=False)
            if process.stdout:
                log_message(f"STDOUT from {script_name_for_log}: {process.stdout.strip()}")
            if process.stderr:
                log_message(f"STDERR from {script_name_for_log}: {process.stderr.strip()}", level=logging.ERROR)

        if process.returncode != 0:
            log_message(f"ERROR: {script_name_for_log} failed with status {process.returncode}.", level=logging.ERROR)
            return False
        log_message(f"{script_name_for_log} completed successfully.")
        return True
    except FileNotFoundError:
        log_message(f"ERROR: Command not found for {script_name_for_log}. Check path: {command_parts[0]}", level=logging.ERROR)
        return False
    except Exception as e:
        log_message(f"ERROR: An unexpected error occurred while running {script_name_for_log}: {e}", level=logging.ERROR)
        return False

def wait_for_file(file_path, timeout_seconds=30, check_non_empty=True):
    log_message(f"Waiting for file '{os.path.basename(file_path)}' to be written (max {timeout_seconds}s)")
    start_time = time.time()
    while time.time() - start_time < timeout_seconds:
        if os.path.isfile(file_path):
            if not check_non_empty or os.path.getsize(file_path) > 0:
                log_message(f"File '{os.path.basename(file_path)}' found and is " + ("not empty." if check_non_empty else "present."))
                return True
        time.sleep(1)
    log_message(f"ERROR: File '{os.path.basename(file_path)}' not found or " + ("is empty" if check_non_empty else "did not appear") + f" after {timeout_seconds}s.", level=logging.ERROR)
    return False

# --- Main Script ---
def main():
    log_message("Starting promo cycle execution (Python v1 - Archival Separated)")

    # Check if the mounted volume is accessible
    if not os.path.isdir(CRON_DIR):
        log_message(f"ERROR: Volume not mounted or directory '{CRON_DIR}' not accessible", level=logging.ERROR)
        sys.exit(1)
    log_message(f"CRON_DIR '{CRON_DIR}' is accessible.")

    # Create LOGS directory if it doesn't exist (for Python script logs from sub-scripts)
    try:
        os.makedirs(LOGS_DIR, exist_ok=True)
        log_message(f"Ensured LOGS directory exists at {LOGS_DIR}")
    except Exception as e:
        log_message(f"ERROR: Could not create LOGS directory at {LOGS_DIR}: {e}", level=logging.ERROR)
        sys.exit(1)

    # 1) Fetch the HTML using AppleScript
    applescript_full_path = os.path.join(CRON_DIR, APPLESCRIPT_NAME)
    if not run_external_command(['osascript', applescript_full_path], APPLESCRIPT_NAME, append_output_to_log=False):
        # Assuming AppleScript might log to its own file as per original shell script's error message
        log_message(f"Check AppleScript execution or its log (e.g., {CRON_DIR}/applescript_log.txt if it creates one).", level=logging.ERROR)
        sys.exit(1)

    # 2) Wait for the HTML file to be written and check if it exists
    if not wait_for_file(HTML_PATH, timeout_seconds=30, check_non_empty=True):
        log_message("Check AppleScript logs or execution.", level=logging.ERROR)
        sys.exit(1)
    log_message("HTML file found and is not empty. Proceeding to parse.")

    # 3) Parse the fetched HTML to an initial CSV
    parser_script_path = os.path.join(CRON_DIR, HTML_PARSER_SCRIPT)
    if not run_external_command([PYTHON_EXEC, parser_script_path], HTML_PARSER_SCRIPT):
        sys.exit(1)

    # 4) Wait for the initial CSV file and check if it exists and is not empty
    if not wait_for_file(CSV_PATH, timeout_seconds=10, check_non_empty=True):
        # Original script had a comment: "Consider exiting if this CSV is crucial for the next step"
        # For now, we'll follow the original shell's non-exit here but log a strong warning.
        log_message(f"Initial CSV file at '{CSV_PATH}' is empty or not found. This might cause issues for scraping.", level=logging.WARNING)
        # If it's critical, uncomment:
        # log_message("Check parse_promo_html_v2.py logs.", level=logging.ERROR)
        # sys.exit(1)
    else:
        log_message("Initial CSV file found. Proceeding to scrape individual promo URLs.")

    # 5) Run the scrape_promos_to_csv_v11.py script (or user's preferred version)
    scraper_script_path = os.path.join(CRON_DIR, PROMO_SCRAPER_SCRIPT)
    if not run_external_command([PYTHON_EXEC, scraper_script_path], PROMO_SCRAPER_SCRIPT):
        sys.exit(1)

    # 6) Find the latest scraped CSV
    log_message(f"Finding latest scraped CSV in '{CSV_OUTPUT_DIR}/'")
    try:
        list_of_csv_files = glob.glob(os.path.join(CSV_OUTPUT_DIR, 'scraped_promos_page_*.csv'))
        if not list_of_csv_files:
            latest_scraped_csv = None
        else:
            latest_scraped_csv = max(list_of_csv_files, key=os.path.getmtime)
    except Exception as e:
        log_message(f"Error finding latest CSV: {e}", level=logging.ERROR)
        latest_scraped_csv = None

    if not latest_scraped_csv:
        log_message(f"ERROR: No scraped CSV files found in '{CSV_OUTPUT_DIR}/' matching 'scraped_promos_page_*.csv'. Skipping database uploads.", level=logging.ERROR)
        # Do not exit the entire script, but log this significant error.
    else:
        log_message(f"Latest scraped CSV found: {latest_scraped_csv}")

        # Upload to remote MySQL
        remote_upload_script_path = os.path.join(CRON_DIR, REMOTE_DB_UPLOAD_SCRIPT)
        remote_upload_cmd = [
            PYTHON_EXEC, remote_upload_script_path,
            "--csv-file", latest_scraped_csv,
            "--table", "amazon_promos",
            "--unique-key", "asin_signature",
            "--chunk-size", "500"
        ]
        log_message(f"Uploading to remote MySQL using {REMOTE_DB_UPLOAD_SCRIPT}: {latest_scraped_csv}")
        if not run_external_command(remote_upload_cmd, REMOTE_DB_UPLOAD_SCRIPT):
            log_message(f"{REMOTE_DB_UPLOAD_SCRIPT} (remote) failed or encountered an error.", level=logging.WARNING) # Log as warning, don't exit
        else:
            log_message("Remote upload completed (or attempted).")

        # 7) Upload the same latest scraped CSV into local MySQL
        local_upload_script_path = os.path.join(CRON_DIR, LOCAL_DB_UPLOAD_SCRIPT)
        local_upload_cmd = [
            PYTHON_EXEC, local_upload_script_path,
            "--csv-file", latest_scraped_csv,
            "--table", "amazon_promos",
            "--unique-key", "asin_signature",
            "--chunk-size", "1000"
        ]
        log_message(f"Uploading to local MySQL using {LOCAL_DB_UPLOAD_SCRIPT}: {latest_scraped_csv}")
        if not run_external_command(local_upload_cmd, LOCAL_DB_UPLOAD_SCRIPT):
            log_message(f"{LOCAL_DB_UPLOAD_SCRIPT} (local) failed or encountered an error.", level=logging.WARNING) # Log as warning, don't exit
        else:
            log_message("Local upload completed (or attempted).")

    log_message("Promo cycle execution (Python v1 - Archival Separated) completed.")
    sys.exit(0)

if __name__ == '__main__':
    main()