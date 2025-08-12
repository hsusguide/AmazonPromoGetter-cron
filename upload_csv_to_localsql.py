#!/usr/bin/env python3
"""
upload_csv_to_localsql.py

Bulk-upload CSV data into a local MySQL table,
using .env.local for configuration.
Renamed from upload_csv_to_mysql.py to target local DB.

Now includes preprocessing of 'rating_stars' and 'reviews_count' fields,
setting 'N/A' to NULL to avoid decimal/int errors.
"""
import os
import csv
import sys
import logging
import argparse
import re
from pathlib import Path
from dotenv import load_dotenv
from decimal import Decimal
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
        description='Bulk upload CSV data to a MySQL table (local DB).'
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
    load_dotenv('.env.local', override=True)
    load_dotenv()
    db_password = os.getenv('DB_PASSWORD') or os.getenv('DB_PASS')
    config = {
        'host': os.getenv('DB_HOST'),
        'port': int(os.getenv('DB_PORT', 3306)),
        'user': os.getenv('DB_USER'),
        'password': db_password,
        'database': os.getenv('DB_NAME')
    }
    missing = [k for k, v in config.items() if not v]
    if missing:
        logging.error(f"Missing DB config keys: {missing}")
        sys.exit(1)
    return config

# Create a connection pool
def create_pool(db_config, pool_name='localpool', pool_size=3):
    try:
        return mysql.connector.pooling.MySQLConnectionPool(
            pool_name=pool_name,
            pool_size=pool_size,
            **db_config
        )
    except Error as e:
        logging.error(f"Error creating connection pool: {e}")
        sys.exit(1)

# Bulk-insert CSV into MySQL with preprocessing
def bulk_insert_csv(pool, csv_path: Path, table: str, chunk_size: int, dry_run: bool):
    inserted = 0
    skipped = 0
    total_rows = 0

    with csv_path.open(newline='', encoding='utf-8') as csvfile:
        reader = csv.DictReader(csvfile)
        columns = reader.fieldnames
        if not columns:
            logging.error("CSV file has no header row.")
            sys.exit(1)

        placeholders = ','.join(['%s'] * len(columns))
        column_list = ','.join([f"`{col}`" for col in columns])
        sql = f"INSERT INTO `{table}` ({column_list}) VALUES ({placeholders})"

        batch = []
        for row in reader:
            total_rows += 1
            # Preprocess date fields
            for dt_field in ('start_date', 'end_date'):
                raw = row.get(dt_field, '').strip()
                if raw:
                    tmp = re.sub(r"\s+[A-Z]{3}$", '', raw)
                    tmp = tmp.replace(' at ', ' ')
                    try:
                        dt_obj = datetime.strptime(tmp, '%B %d, %Y %I:%M %p')
                        row[dt_field] = dt_obj.strftime('%Y-%m-%d %H:%M:%S')
                    except ValueError:
                        row[dt_field] = None
                else:
                    row[dt_field] = None
            # Preprocess price_original
            price_raw = row.get('price_original', '').strip()
            if price_raw and price_raw not in ('N/A', ''):
                price_clean = price_raw.replace('$', '').replace(',', '')
                try:
                    row['price_original'] = str(Decimal(price_clean))
                except Exception:
                    row['price_original'] = None
            else:
                row['price_original'] = None
            # Preprocess rating_stars
            rating_raw = row.get('rating_stars', '').strip()
            if rating_raw and rating_raw != 'N/A':
                try:
                    # Normalize to one decimal
                    row['rating_stars'] = str(Decimal(rating_raw))
                except Exception:
                    row['rating_stars'] = None
            else:
                row['rating_stars'] = None
            # Preprocess reviews_count
            reviews_raw = row.get('reviews_count', '').strip()
            if reviews_raw and reviews_raw.isdigit():
                row['reviews_count'] = int(reviews_raw)
            else:
                row['reviews_count'] = None

            values = [row[col] for col in columns]
            batch.append(values)

            if len(batch) >= chunk_size:
                if not dry_run:
                    ins, skp = execute_batch(pool, sql, batch)
                    inserted += ins; skipped += skp
                else:
                    skipped += len(batch)
                batch.clear()

        if batch:
            if not dry_run:
                ins, skp = execute_batch(pool, sql, batch)
                inserted += ins; skipped += skp
            else:
                skipped += len(batch)

    logging.info(f"Total rows processed: {total_rows}")
    logging.info(f"Inserted rows: {inserted}")
    logging.info(f"Skipped rows: {skipped} (duplicates/errors or dry-run)")

# Execute batch with fallback
def execute_batch(pool, sql: str, data_batch: list):
    conn = pool.get_connection()
    cursor = conn.cursor()
    ins = 0; skp = 0
    try:
        conn.start_transaction()
        cursor.executemany(sql, data_batch)
        ins = cursor.rowcount
        conn.commit()
    except Error as e:
        conn.rollback()
        logging.warning(f"Batch insert error: {e}. Row-by-row fallback.")
        for vals in data_batch:
            try:
                cursor.execute(sql, vals)
                conn.commit(); ins += 1
            except Error:
                skp += 1
    finally:
        cursor.close(); conn.close()
    return ins, skp

if __name__ == '__main__':
    setup_logging()
    args = parse_args()
    cfg = load_db_config()
    pool = create_pool(cfg)
    bulk_insert_csv(pool, args.csv_file, args.table, args.chunk_size, args.dry_run)
