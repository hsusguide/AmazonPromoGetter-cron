#!/usr/bin/env python3
"""
fix_null_end_dates_v1.py

Scans CSV files in a specified directory for 'promo_url' and 'end_date'.
For each entry, if a corresponding row in the local MySQL 'amazon_promos' table
has a NULL 'end_date', this script attempts to update it with the parsed 'end_date'
from the CSV.

- Uses LOCAL_ prefixed variables from .env for DB configuration.
- Parses 'end_date' from human-readable text (e.g., "Jun 30, 2025 at 11:59 PM PDT")
  into SQL DATETIME format, handling abbreviated month names.
- Logs operations, including successful updates, skipped rows (due to invalid CSV dates),
  and rows not needing an update (DB end_date already set or no match).
- Includes a --dry-run mode.
"""
import os
import csv
import sys
import logging
import argparse
import re
from pathlib import Path
from dotenv import load_dotenv
from datetime import datetime
import mysql.connector
from mysql.connector import pooling, Error
from typing import Optional, List

# Configure logging
def setup_logging():
    logging.basicConfig(
        level=logging.INFO, # Set to logging.DEBUG for more verbose date parsing attempts
        format='%(asctime)s [%(levelname)s] %(message)s',
        handlers=[logging.StreamHandler(sys.stdout)]
    )

# Parse CLI arguments
def parse_args():
    parser = argparse.ArgumentParser(
        description='Update NULL end_dates in a local MySQL table from CSV files.'
    )
    parser.add_argument('--csv-dir', type=Path, required=True,
                        help='Path to the directory containing the source CSV files (e.g., ./CSV_OUTPUT)')
    parser.add_argument('--table', '-t', type=str, default='amazon_promos',
                        help='MySQL table name to update (default: amazon_promos)')
    parser.add_argument('--promo-url-col', type=str, default='promo_url',
                        help="Name of the 'promo_url' column in the CSV files (default: promo_url)")
    parser.add_argument('--end-date-col', type=str, default='end_date',
                        help="Name of the 'end_date' column in the CSV files (default: end_date)")
    parser.add_argument('--dry-run', action='store_true',
                        help="Simulate updates and report actions, but don't write to DB")
    return parser.parse_args()

# Load DB credentials
def load_db_config():
    current_script_dir = Path(__file__).parent.resolve()
    env_local_path = current_script_dir / ".env.local"
    env_path = current_script_dir / ".env"
    dotenv_path_to_load = None
    if env_local_path.exists(): dotenv_path_to_load = env_local_path
    elif env_path.exists(): dotenv_path_to_load = env_path
    if dotenv_path_to_load: load_dotenv(dotenv_path=dotenv_path_to_load)
    
    db_password = os.getenv('LOCAL_PASS')
    config = {
        'host': os.getenv('LOCAL_HOST'), 'port': int(os.getenv('LOCAL_PORT', 3306)),
        'user': os.getenv('LOCAL_USER'), 'password': db_password,
        'database': os.getenv('LOCAL_DB')
    }
    if not all(config[k] for k in ['host', 'user', 'database']):
        logging.error(f"Missing essential Local DB config keys (LOCAL_HOST, LOCAL_USER, LOCAL_DB).")
        sys.exit(1)
    logging.info(f"Local DB Config: Host={config['host']}, User={config['user']}, DB={config['database']}")
    return config

# Create a connection pool
def create_pool(db_config, pool_name='local_fix_end_dates_pool', pool_size=1): # Smaller pool for this task
    try:
        return mysql.connector.pooling.MySQLConnectionPool(pool_name=pool_name, pool_size=pool_size, **db_config)
    except Error as e:
        logging.error(f"Error creating connection pool for Local DB: {e}")
        sys.exit(1)

def parse_date_from_csv(raw_date_str: str, row_identifier: str, field_name: str) -> Optional[str]:
    """Parses a date string from CSV into 'YYYY-MM-DD HH:MM:SS' format or returns None."""
    if not raw_date_str or raw_date_str.upper() == 'N/A':
        return None
    
    # Cleaning logic consistent with upload scripts
    # Removes timezone abbreviations like PST, PDT, EST, EDT (3 or 4 letters)
    # Replaces " at " with a space
    tmp_date = re.sub(r"\s+[A-Z]{3,4}$", '', raw_date_str.strip()).replace(' at ', ' ')
    
    try:
        # Use %b for abbreviated month names (e.g., "Jun")
        dt_obj = datetime.strptime(tmp_date, '%b %d, %Y %I:%M %p')
        return dt_obj.strftime('%Y-%m-%d %H:%M:%S')
    except ValueError:
        logging.debug(f"Date parsing error for {field_name} in {row_identifier}: '{raw_date_str}' (cleaned to '{tmp_date}'). Will not update.")
        return None

def process_csv_files(pool, csv_dir: Path, table: str, promo_url_col: str, end_date_col: str, dry_run: bool):
    total_rows_scanned_csv = 0
    update_attempts = 0
    successful_updates = 0
    skipped_invalid_csv_date = 0
    skipped_db_date_not_null = 0
    skipped_no_db_match = 0

    csv_files = sorted(list(csv_dir.glob('*.csv'))) # Process in some order, e.g., oldest first
    if not csv_files:
        logging.info(f"No CSV files found in directory: {csv_dir}")
        return

    logging.info(f"Found {len(csv_files)} CSV files to process in {csv_dir}.")

    conn = None
    cursor = None

    try:
        conn = pool.get_connection()
        cursor = conn.cursor(dictionary=True) # Use dictionary cursor to access by column name

        for csv_file_path in csv_files:
            logging.info(f"Processing CSV file: {csv_file_path.name}")
            rows_in_this_csv = 0
            try:
                with csv_file_path.open(newline='', encoding='utf-8-sig') as csvfile:
                    reader = csv.DictReader(csvfile)
                    # Fix: Check if fieldnames exists and contains required columns
                    if reader.fieldnames is None or promo_url_col not in reader.fieldnames or end_date_col not in reader.fieldnames:
                        logging.warning(f"Skipping CSV {csv_file_path.name}: missing required columns '{promo_url_col}' or '{end_date_col}'.")
                        continue

                    for i, row_from_csv in enumerate(reader):
                        total_rows_scanned_csv += 1
                        rows_in_this_csv += 1
                        
                        csv_promo_url = row_from_csv.get(promo_url_col, '').strip()
                        csv_end_date_str = row_from_csv.get(end_date_col, '').strip()

                        if not csv_promo_url:
                            logging.debug(f"CSV row {i+1} in {csv_file_path.name}: Skipping, {promo_url_col} is empty.")
                            continue

                        parsed_end_date_sql_format = parse_date_from_csv(csv_end_date_str, f"CSV row {i+1} ('{csv_promo_url}') in {csv_file_path.name}", end_date_col)

                        if not parsed_end_date_sql_format:
                            logging.info(f"CSV row {i+1} ('{csv_promo_url}') in {csv_file_path.name}: Skipped update, invalid or N/A end_date in CSV ('{csv_end_date_str}').")
                            skipped_invalid_csv_date += 1
                            continue
                        
                        # Check the database
                        select_sql = f"SELECT id, end_date FROM `{table}` WHERE `promo_url` = %s"
                        cursor.execute(select_sql, (csv_promo_url,))
                        db_rows = cursor.fetchall()

                        if not db_rows:
                            logging.debug(f"CSV row {i+1} ('{csv_promo_url}') in {csv_file_path.name}: No matching record found in DB table '{table}'.")
                            skipped_no_db_match +=1
                            continue

                        for db_row in db_rows: # Handle if promo_url is not unique (though it should be for this logic)
                            if db_row['end_date'] is None:
                                update_attempts += 1
                                if not dry_run:
                                    update_sql = f"UPDATE `{table}` SET `end_date` = %s WHERE `id` = %s AND `end_date` IS NULL"
                                    try:
                                        cursor.execute(update_sql, (parsed_end_date_sql_format, db_row['id']))
                                        conn.commit()
                                        if cursor.rowcount > 0:
                                            successful_updates += 1
                                            logging.info(f"DB Row ID {db_row['id']} (promo_url: {csv_promo_url}): Successfully updated end_date to {parsed_end_date_sql_format}.")
                                        else:
                                            # This could happen if another process updated it between SELECT and UPDATE
                                            logging.warning(f"DB Row ID {db_row['id']} (promo_url: {csv_promo_url}): Update attempted but 0 rows affected (was end_date already updated by another process?).")
                                    except Error as e_update:
                                        logging.error(f"DB Row ID {db_row['id']} (promo_url: {csv_promo_url}): SQL UPDATE error: {e_update}")
                                        if conn: conn.rollback()
                                else: # Dry run
                                    logging.info(f"[DRY RUN] Would update DB Row ID {db_row['id']} (promo_url: {csv_promo_url}) end_date to {parsed_end_date_sql_format}.")
                                    successful_updates +=1 # Count as success for dry run reporting
                            else:
                                logging.debug(f"DB Row ID {db_row['id']} (promo_url: {csv_promo_url}): Skipped update, end_date already set in DB to {db_row['end_date']}.")
                                skipped_db_date_not_null +=1
            except Exception as e_csv:
                logging.error(f"Error processing CSV file {csv_file_path.name}: {e_csv}")
            logging.info(f"Finished processing {rows_in_this_csv} rows from {csv_file_path.name}.")

    except Error as e_db:
        logging.error(f"Database connection error: {e_db}")
    finally:
        if cursor: cursor.close()
        if conn: conn.close()

    logging.info("--- End Date Fix Summary ---")
    logging.info(f"Total CSV files scanned: {len(csv_files)}")
    logging.info(f"Total rows scanned across all CSVs: {total_rows_scanned_csv}")
    logging.info(f"Update attempts (DB end_date was NULL and CSV end_date was valid): {update_attempts}")
    if dry_run:
        logging.info(f"Rows that would have been updated (DRY RUN): {successful_updates}")
    else:
        logging.info(f"Rows successfully updated in DB: {successful_updates}")
    logging.info(f"Rows skipped (invalid/N-A end_date in CSV): {skipped_invalid_csv_date}")
    logging.info(f"Rows skipped (DB end_date was already set/NOT NULL): {skipped_db_date_not_null}")
    logging.info(f"Rows skipped (no matching promo_url found in DB): {skipped_no_db_match}")

if __name__ == '__main__':
    setup_logging()
    args = parse_args()
    
    if not args.csv_dir.is_dir():
        logging.error(f"CSV directory not found or is not a directory: {args.csv_dir}")
        sys.exit(1)
        
    db_connection_config = load_db_config()
    db_pool = create_pool(db_connection_config) 
        
    process_csv_files(db_pool, args.csv_dir, args.table, args.promo_url_col, args.end_date_col, args.dry_run)
    logging.info("Script to fix NULL end_dates finished.")