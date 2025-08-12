#!/usr/bin/env python3
"""
upload_csv_to_mysql_v2.py

A robust CLI tool to bulk-upload CSV data into a MySQL table (typically remote),
with preprocessing of dates, prices, ratings, and review counts.
- Parses 'start_date'/'end_date' from human-readable text into SQL DATETIME format.
- Cleans 'price_original' from text like "$4.00" into a decimal string.
- Preprocesses 'rating_stars' and 'reviews_count', setting 'N/A' to NULL.
- Skips rows if 'asin_signature', 'title', or 'price_original' are N/A or empty.
- Logs skipped rows to a 'skipped_rows_remote_YYYYMMDD_HHMMSS.csv' file.

Top-tier practices:
- Config via .env/.env.local
- Parameterized SQL
- Chunked inserts with fallback
- Logging and dry-run support
"""
import os
import csv
import sys
import logging
import argparse
import re
from pathlib import Path
from dotenv import load_dotenv
from decimal import Decimal, InvalidOperation
from datetime import datetime
import mysql.connector
from mysql.connector import pooling, Error

# Configure logging
def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(message)s',
        handlers=[logging.StreamHandler(sys.stdout)]
    )

# Parse CLI arguments
def parse_args():
    parser = argparse.ArgumentParser(
        description='Bulk upload CSV data to a MySQL table.'
    )
    parser.add_argument('--csv-file', '-c', type=Path, required=True,
                        help='Path to the source CSV file')
    parser.add_argument('--table', '-t', required=True,
                        help='MySQL table name to insert into')
    parser.add_argument('--chunk-size', '-n', type=int, default=1000,
                        help='Rows per batch insert')
    parser.add_argument('--dry-run', action='store_true',
                        help="Parse and report only, don't write to DB")
    return parser.parse_args()

# Load DB credentials from .env.local, then fallback to .env
def load_db_config():
    load_dotenv('.env.local', override=True) # Prioritize .env.local
    load_dotenv() # Fallback to .env
    db_password = os.getenv('DB_PASSWORD') or os.getenv('DB_PASS') # Check DB_PASSWORD first
    config = {
        'host': os.getenv('DB_HOST'),
        'port': int(os.getenv('DB_PORT', 3306)),
        'user': os.getenv('DB_USER'),
        'password': db_password,
        'database': os.getenv('DB_NAME')
    }
    # Check for essential missing config keys
    essential_missing = [k for k in ['host', 'user', 'database'] if not config[k]]
    if essential_missing:
        logging.error(f"Missing essential DB config keys: {essential_missing} (checked .env.local and .env)")
        sys.exit(1)
    
    # Soft warning for password if not root and password is blank
    if os.getenv('DB_HOST') and not db_password and os.getenv('DB_USER') != 'root':
        logging.warning("DB_PASSWORD/DB_PASS is not set. This might be an issue unless the DB user has no password.")
    return config

# Create a connection pool
def create_pool(db_config, pool_name='remotepool', pool_size=3): # Changed pool_name
    try:
        return mysql.connector.pooling.MySQLConnectionPool(
            pool_name=pool_name,
            pool_size=pool_size,
            **db_config
        )
    except Error as e:
        logging.error(f"Error creating connection pool: {e}")
        sys.exit(1)

# Bulk-insert CSV into MySQL with preprocessing and skipping rows
def bulk_insert_csv(pool, csv_path: Path, table: str, chunk_size: int, dry_run: bool, script_dir: Path):
    inserted_count = 0
    db_skipped_count = 0 
    critically_skipped_count = 0 
    total_rows_read = 0

    critical_fields = ['asin_signature', 'title', 'price_original']

    logs_dir = script_dir / 'LOGS'
    logs_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    skipped_log_filename = logs_dir / f'skipped_rows_remote_{timestamp}.csv' # Differentiated log name
    
    skipped_log_file = None
    skipped_log_writer = None

    try:
        with csv_path.open(newline='', encoding='utf-8') as csvfile:
            reader = csv.DictReader(csvfile)
            original_columns = reader.fieldnames
            if not original_columns:
                logging.error(f"CSV file '{csv_path}' has no header row or is empty.")
                return

            for crit_field in critical_fields:
                if crit_field not in original_columns:
                    logging.error(f"Critical column '{crit_field}' not found in CSV header. CSV columns: {original_columns}")
                    return

            skipped_log_fieldnames = original_columns + ['skip_reason']
            skipped_log_file = skipped_log_filename.open('w', newline='', encoding='utf-8')
            skipped_log_writer = csv.DictWriter(skipped_log_file, fieldnames=skipped_log_fieldnames)
            skipped_log_writer.writeheader()

            placeholders = ','.join(['%s'] * len(original_columns))
            column_list = ','.join([f"`{col}`" for col in original_columns])
            sql = f"INSERT INTO `{table}` ({column_list}) VALUES ({placeholders})"

            batch = []
            for i, row_from_csv in enumerate(reader):
                total_rows_read += 1
                current_row_data = dict(row_from_csv) 

                skip_this_row = False
                missing_critical_info_list = []

                asin_sig_val = current_row_data.get('asin_signature', '').strip()
                if not asin_sig_val or asin_sig_val.upper() == 'N/A':
                    skip_this_row = True
                    missing_critical_info_list.append("asin_signature")

                title_val = current_row_data.get('title', '').strip()
                if not title_val or title_val.upper() == 'N/A':
                    skip_this_row = True
                    missing_critical_info_list.append("title")
                
                price_orig_raw_val = current_row_data.get('price_original', '').strip()
                if not price_orig_raw_val or price_orig_raw_val.upper() == 'N/A':
                    skip_this_row = True
                    missing_critical_info_list.append("price_original")

                if skip_this_row:
                    critically_skipped_count += 1
                    skip_reason_str = f"Missing/N/A: {', '.join(missing_critical_info_list)}"
                    logging.info(f"Row {i+1}: Skipped (Remote DB). Reason: {skip_reason_str}.")
                    
                    row_to_log = dict(row_from_csv)
                    row_to_log['skip_reason'] = skip_reason_str
                    skipped_log_writer.writerow(row_to_log)
                    continue 

                try:
                    for dt_field in ('start_date', 'end_date'):
                        if dt_field in current_row_data:
                            raw_date = current_row_data.get(dt_field, '').strip()
                            if raw_date and raw_date.upper() != 'N/A':
                                tmp_date = re.sub(r"\s+[A-Z]{3}$", '', raw_date)
                                tmp_date = tmp_date.replace(' at ', ' ')
                                try:
                                    dt_obj = datetime.strptime(tmp_date, '%B %d, %Y %I:%M %p')
                                    current_row_data[dt_field] = dt_obj.strftime('%Y-%m-%d %H:%M:%S')
                                except ValueError as ve:
                                    logging.debug(f"Row {i+1}: Date parsing error for '{dt_field}': {raw_date} -> {ve}. Setting to NULL.")
                                    current_row_data[dt_field] = None
                            else:
                                current_row_data[dt_field] = None
                    
                    price_clean = price_orig_raw_val.replace('$', '').replace(',', '')
                    try:
                        current_row_data['price_original'] = str(Decimal(price_clean))
                    except InvalidOperation:
                        logging.debug(f"Row {i+1}: Price conversion error for '{price_orig_raw_val}'. Setting to NULL.")
                        current_row_data['price_original'] = None
                    
                    if 'rating_stars' in current_row_data:
                        rating_raw = current_row_data.get('rating_stars', '').strip()
                        if rating_raw and rating_raw.upper() != 'N/A':
                            try:
                                current_row_data['rating_stars'] = str(Decimal(rating_raw)) 
                            except InvalidOperation:
                                logging.debug(f"Row {i+1}: Rating conversion error for '{rating_raw}'. Setting to NULL.")
                                current_row_data['rating_stars'] = None
                        else:
                            current_row_data['rating_stars'] = None

                    if 'reviews_count' in current_row_data:
                        reviews_raw = current_row_data.get('reviews_count', '').strip().replace(',', '')
                        if reviews_raw and reviews_raw.isdigit():
                            current_row_data['reviews_count'] = int(reviews_raw)
                        else:
                            if reviews_raw.upper() != 'N/A' and reviews_raw != '':
                                 logging.debug(f"Row {i+1}: Reviews count '{reviews_raw}' is not a valid integer. Setting to NULL.")
                            current_row_data['reviews_count'] = None
                    
                    final_values_for_sql = [current_row_data.get(col_header, None) for col_header in original_columns]
                    batch.append(final_values_for_sql)

                except Exception as e: 
                    logging.error(f"Row {i+1}: Unexpected error during preprocessing: {e}. Row data: {current_row_data}. Skipping this row for DB.")
                    critically_skipped_count +=1 
                    row_to_log_error = dict(row_from_csv)
                    row_to_log_error['skip_reason'] = f"Preprocessing Error: {e}"
                    skipped_log_writer.writerow(row_to_log_error)
                    continue

                if len(batch) >= chunk_size:
                    if not dry_run:
                        ins, skp = execute_batch(pool, sql, batch, original_columns, skipped_log_writer)
                        inserted_count += ins
                        db_skipped_count += skp
                        logging.info(f"Batch processed (Remote DB). Inserted: {ins}, DB Skipped/Logged: {skp}")
                    else:
                        logging.info(f"Dry run: Would attempt to insert {len(batch)} rows (Remote DB).")
                        db_skipped_count += len(batch) 
                    batch.clear()

            if batch:
                if not dry_run:
                    ins, skp = execute_batch(pool, sql, batch, original_columns, skipped_log_writer)
                    inserted_count += ins
                    db_skipped_count += skp
                    logging.info(f"Final batch processed (Remote DB). Inserted: {ins}, DB Skipped/Logged: {skp}")
                else:
                    logging.info(f"Dry run: Would attempt to insert {len(batch)} rows (final batch, Remote DB).")
                    db_skipped_count += len(batch)
        
    finally:
        if skipped_log_file:
            skipped_log_file.close()
            logging.info(f"Skipped rows log (Remote DB) saved to: {skipped_log_filename}")
            if critically_skipped_count == 0 and db_skipped_count == 0 and total_rows_read > 0:
                 try:
                     with skipped_log_filename.open('r', encoding='utf-8') as f_check:
                         f_check.readline() 
                         if not f_check.readline(): 
                             logging.info(f"No rows were skipped for Remote DB. Deleting empty log file: {skipped_log_filename}")
                             skipped_log_filename.unlink()
                 except Exception as e_del:
                     logging.warning(f"Could not check or delete empty skipped log file (Remote DB): {e_del}")

    logging.info("--- Remote DB Upload Summary ---")
    logging.info(f"Total rows read from CSV: {total_rows_read}")
    logging.info(f"Rows skipped due to missing critical data (logged to file): {critically_skipped_count}")
    if not dry_run:
        logging.info(f"Rows successfully inserted into Remote DB: {inserted_count}")
        logging.info(f"Rows skipped by Remote DB (duplicates/errors during insert, also logged): {db_skipped_count}")
    else:
        logging.info(f"Rows that would have been processed for Remote DB insertion (dry run): {db_skipped_count}")

# Execute batch with fallback for individual row errors
def execute_batch(pool, sql: str, data_batch: list, original_columns: list, skipped_log_writer: csv.DictWriter):
    conn = None
    cursor = None
    inserted_this_batch = 0
    skipped_this_batch = 0
    try:
        conn = pool.get_connection()
        cursor = conn.cursor()
        conn.start_transaction()
        cursor.executemany(sql, data_batch)
        inserted_this_batch = cursor.rowcount
        conn.commit()
    except Error as batch_err:
        logging.warning(f"Batch insert error (Remote DB): {batch_err}. Attempting row-by-row fallback.")
        if conn: conn.rollback()
        
        if cursor: cursor.close()
        if conn: cursor = conn.cursor()
        else:
            logging.error("Connection lost before fallback (Remote DB). Cannot process batch.")
            for i, row_values in enumerate(data_batch):
                row_dict = dict(zip(original_columns, row_values))
                row_dict['skip_reason'] = f"Remote DB Batch Error (No Connection for Fallback): {batch_err}"
                skipped_log_writer.writerow(row_dict)
            return 0, len(data_batch)

        inserted_this_batch = 0 
        for i, individual_row_values in enumerate(data_batch):
            try:
                cursor.execute(sql, individual_row_values)
                conn.commit() 
                inserted_this_batch += 1
            except Error as row_err:
                logging.debug(f"Row insert error (Remote DB fallback): {row_err}. Skipping and logging row.")
                conn.rollback() 
                skipped_this_batch += 1
                row_dict_skipped = dict(zip(original_columns, individual_row_values))
                row_dict_skipped['skip_reason'] = f"Remote DB Row Error (Fallback): {row_err}"
                skipped_log_writer.writerow(row_dict_skipped)
    finally:
        if cursor: cursor.close()
        if conn: conn.close()
    return inserted_this_batch, skipped_this_batch

if __name__ == '__main__':
    setup_logging()
    args = parse_args()
    
    current_script_dir = Path(__file__).parent.resolve()

    if not args.csv_file.is_file():
        logging.error(f"CSV file not found: {args.csv_file}")
        sys.exit(1)
        
    db_connection_config = load_db_config()
    db_pool = create_pool(db_connection_config) # Pool name 'remotepool' is set in create_pool default
        
    bulk_insert_csv(db_pool, args.csv_file, args.table, args.chunk_size, args.dry_run, current_script_dir)
    logging.info("Script for remote DB upload finished.")
