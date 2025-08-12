#!/usr/bin/env python3
"""
import_to_mysql.py

Reads cron_promo_page.csv and inserts each row into the amazon_promos table on Hostinger.
"""
import os
import csv
from datetime import datetime
from dotenv import load_dotenv
import mysql.connector

# --- Load DB config from .env ---
ENV_PATH = '/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/.env'
load_dotenv(dotenv_path=ENV_PATH)

DB_CONFIG = {
    'host':     os.getenv('DB_HOST'),
    'user':     os.getenv('DB_USER'),
    'password': os.getenv('DB_PASS'),
    'database': os.getenv('DB_NAME'),
}

# --- Paths ---
BASE_DIR = '/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/'
CSV_PATH = os.path.join(BASE_DIR, 'cron_promo_page.csv')


def parse_datetime(dt_str):
    """
    Convert strings like 'Apr 30, 2025 at 01:00 PM PDT' into a datetime.
    Strips the final timezone token before parsing.
    """
    dt_clean = dt_str.rsplit(' ', 1)[0]
    return datetime.strptime(dt_clean, '%b %d, %Y at %I:%M %p')


def import_csv():
    # Connect to MySQL
    conn = mysql.connector.connect(**DB_CONFIG)
    cursor = conn.cursor()

    # Read CSV and insert
    with open(CSV_PATH, newline='', encoding='utf8') as f:
        reader = csv.DictReader(f)
        rows_inserted = 0
        for row in reader:
            url       = row.get('promo_url', '').strip()
            category  = row.get('category', '').strip()
            discount  = row.get('discount_percent', '').strip() or None
            brand     = row.get('company', '').strip()
            code      = row.get('promo_code', '').strip()
            start_dt  = parse_datetime(row['start_date']) if row.get('start_date') else None
            end_dt    = parse_datetime(row['end_date'])   if row.get('end_date')   else None

            cursor.execute(
                """
                INSERT INTO amazon_promos
                  (url, is_multi_item, category, discount_pct, brand, asin, code, start_dt, end_dt)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (url, False, category, discount, brand, None, code, start_dt, end_dt)
            )
            rows_inserted += 1

    # Commit and close
    conn.commit()
    cursor.close()
    conn.close()
    print(f"Imported {rows_inserted} rows into amazon_promos")


if __name__ == '__main__':
    import_csv()
