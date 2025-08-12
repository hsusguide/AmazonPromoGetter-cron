#!/usr/bin/env python3
"""
upload_csv_to_mysql_v4.py

This version is modified to work with a database where 'price_discounted'
is a generated column. It no longer attempts to calculate or insert a value
for this field.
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

def setup_logging():
    """Configures basic logging for the script."""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(message)s',
        handlers=[logging.StreamHandler(sys.stdout)]
    )

def parse_args():
    """Parses command-line arguments."""
    parser = argparse.ArgumentParser(description='Bulk upload/update CSV data to a REMOTE MySQL table.')
    parser.add_argument('--csv-file', '-c', type=Path, required=True, help='Path to the source CSV file')
    parser.add_argument('--table', '-t', required=True, help='MySQL table name')
    parser.add_argument('--unique-key', '-uk', type=str, default='asin_signature', help='Unique key column for upsert')
    parser.add_argument('--chunk-size', '-n', type=int, default=500, help='Rows per batch')
    parser.add_argument('--dry-run', action='store_true', help="Parse and report only, don't write to DB")
    return parser.parse_args()

def load_db_config():
    """Loads database configuration from .env files."""
    current_script_dir = Path(__file__).parent.resolve()
    env_local_path = current_script_dir / ".env.local"
    env_path = current_script_dir / ".env"
    if env_path.exists(): load_dotenv(dotenv_path=env_path)
    if env_local_path.exists(): load_dotenv(dotenv_path=env_local_path, override=True)
    
    config = {
        'host': os.getenv('DB_HOST'),
        'port': int(os.getenv('DB_PORT', 3306)),
        'user': os.getenv('DB_USER'),
        'password': os.getenv('DB_PASSWORD') or os.getenv('DB_PASS'),
        'database': os.getenv('DB_NAME')
    }
    if not all(config[k] for k in ['host', 'user', 'database']):
        logging.error("Missing essential Remote DB config keys in .env files")
        sys.exit(1)
    logging.info(f"Remote DB Config loaded: Host={config['host']}, User={config['user']}, DB={config['database']}")
    return config

def create_pool(db_config, pool_name='remotepool_v4', pool_size=3):
    """Creates a MySQL connection pool."""
    try:
        return mysql.connector.pooling.MySQLConnectionPool(pool_name=pool_name, pool_size=pool_size, **db_config)
    except Error as e:
        logging.error(f"Error creating connection pool for Remote DB: {e}")
        sys.exit(1)

def execute_upsert_batch(pool, sql, batch, columns, writer):
    """Executes a single batch of upsert operations."""
    conn, cursor = None, None
    op, upd, skp = 0, 0, 0
    try:
        conn = pool.get_connection()
        cursor = conn.cursor()
        for row_tuple in batch:
            try:
                cursor.execute(sql, row_tuple)
                if cursor.rowcount > 0: op += 1
                if cursor.rowcount == 2: upd += 1 # A count of 2 indicates an update occurred
            except Error as e:
                skp += 1
                row_dict = dict(zip(columns, row_tuple))
                row_dict['skip_reason'] = f"DB Error: {e}"
                writer.writerow(row_dict)
        conn.commit()
    except Error as e:
        if conn: conn.rollback()
        logging.error(f"Batch upsert failed: {e}. Logging remaining rows in batch.")
        # Log all rows in the failed batch
        for row_tuple in batch:
            skp += 1
            row_dict = dict(zip(columns, row_tuple))
            row_dict['skip_reason'] = f"Batch DB Error: {e}"
            writer.writerow(row_dict)
    finally:
        if cursor: cursor.close()
        if conn: conn.close()
    return op, upd, skp

def bulk_upsert_csv(pool, csv_path: Path, table: str, unique_key_column: str, chunk_size: int, dry_run: bool, script_dir: Path):
    """Main function to read, process, and upload the CSV data."""
    operated_count, skipped_due_to_db_error_count, critically_skipped_count, total_rows_read, updated_count = 0, 0, 0, 0, 0
    
    logs_dir = script_dir / 'LOGS'; logs_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    skipped_log_filename = logs_dir / f'skipped_rows_remote_v4_{timestamp}.csv'
    
    skipped_log_file = None
    skipped_log_writer = None

    try:
        with csv_path.open(newline='', encoding='utf-8-sig') as csvfile:
            reader = csv.DictReader(csvfile)
            csv_columns = reader.fieldnames
            if not csv_columns:
                logging.error(f"CSV file '{csv_path}' is empty or has no header.")
                return

            # --- MODIFICATION: Exclude price_discounted from the column list ---
            db_columns_for_insert = [col for col in csv_columns if col != 'price_discounted']
            
            critical_fields = ['asin_signature', 'title', 'price_original']
            for crit_field in critical_fields:
                if crit_field not in db_columns_for_insert:
                    logging.error(f"Critical column '{crit_field}' not found in CSV. Columns: {csv_columns}")
                    return
            
            skipped_log_fieldnames = db_columns_for_insert + ['skip_reason']
            skipped_log_file = skipped_log_filename.open('w', newline='', encoding='utf-8')
            skipped_log_writer = csv.DictWriter(skipped_log_file, fieldnames=skipped_log_fieldnames)
            skipped_log_writer.writeheader()

            column_list_sql = ','.join([f"`{col}`" for col in db_columns_for_insert])
            placeholders_sql = ','.join(['%s'] * len(db_columns_for_insert))
            update_clause_parts = [f"`{col}`=VALUES(`{col}`)" for col in db_columns_for_insert if col != unique_key_column]
            update_clause_sql = ', '.join(update_clause_parts)
            sql = f"INSERT INTO `{table}` ({column_list_sql}) VALUES ({placeholders_sql}) ON DUPLICATE KEY UPDATE {update_clause_sql}"
            logging.info(f"SQL Upsert template: {sql}")

            batch = []
            for i, row in enumerate(reader):
                total_rows_read += 1
                
                missing_fields = [f for f in critical_fields if not row.get(f) or str(row.get(f)).upper() == 'N/A']
                if missing_fields:
                    critically_skipped_count += 1
                    reason = f"Missing/N/A critical data: {', '.join(missing_fields)}"
                    row['skip_reason'] = reason
                    skipped_log_writer.writerow(row)
                    continue

                # Preprocess dates and prices
                for dt_field in ('start_date', 'end_date'):
                    raw_date = row.get(dt_field, '').strip()
                    if raw_date and raw_date.upper() != 'N/A':
                        try:
                            tmp_date = re.sub(r"\s+[A-Z]{3,4}$", '', raw_date).replace(' at ', ' ')
                            dt_obj = datetime.strptime(tmp_date, '%b %d, %Y %I:%M %p')
                            row[dt_field] = dt_obj.strftime('%Y-%m-%d %H:%M:%S')
                        except ValueError: row[dt_field] = None
                    else: row[dt_field] = None
                
                raw_price = str(row.get('price_original', '')).strip()
                if raw_price and raw_price.upper() != 'N/A':
                    try: row['price_original'] = str(Decimal(raw_price.replace('$', '').replace(',', '')))
                    except InvalidOperation: row['price_original'] = None
                else: row['price_original'] = None

                final_values = [row.get(col) for col in db_columns_for_insert]
                batch.append(tuple(final_values))

                if len(batch) >= chunk_size:
                    if not dry_run:
                        op, upd, skp = execute_upsert_batch(pool, sql, batch, db_columns_for_insert, skipped_log_writer)
                        operated_count += op; updated_count += upd; skipped_due_to_db_error_count += skp
                    else:
                        logging.info(f"Dry run: Would process batch of {len(batch)} rows.")
                    batch.clear()

            if batch:
                if not dry_run:
                    op, upd, skp = execute_upsert_batch(pool, sql, batch, db_columns_for_insert, skipped_log_writer)
                    operated_count += op; updated_count += upd; skipped_due_to_db_error_count += skp
                else:
                    logging.info(f"Dry run: Would process final batch of {len(batch)} rows.")
    
    finally:
        if skipped_log_file: skipped_log_file.close()

    logging.info("--- Remote DB Upsert Summary (v4) ---")
    logging.info(f"Total rows read from CSV: {total_rows_read}")
    logging.info(f"Rows skipped (pre-DB validation): {critically_skipped_count}")
    if not dry_run:
        logging.info(f"Rows inserted: {operated_count - updated_count}")
        logging.info(f"Rows updated: {updated_count}")
        logging.info(f"Rows skipped (DB error): {skipped_due_to_db_error_count}")
    else:
        logging.info(f"Total rows that would be processed (dry run): {total_rows_read - critically_skipped_count}")


if __name__ == '__main__':
    setup_logging()
    args = parse_args()
    db_config = load_db_config()
    db_pool = create_pool(db_config)
    bulk_upsert_csv(db_pool, args.csv_file, args.table, args.unique_key, args.chunk_size, args.dry_run, Path(__file__).parent)
    logging.info("Script finished.")
