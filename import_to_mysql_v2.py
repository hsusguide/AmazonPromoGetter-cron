#!/usr/bin/env python3
"""
import_to_mysql_v2.py

Reads cron_promo_page.csv, scrapes each promo URL for details, and upserts into the amazon_promos table on Hostinger.
Includes batching every 15 rows, randomized delays, deduplication, connection keep-alive, retry logic, and scraping of stars_rating and reviews_count directly from the promo page.
"""

import os
import csv
import re
import time
import random
from datetime import datetime
from dotenv import load_dotenv
import mysql.connector
from mysql.connector import OperationalError
from playwright.sync_api import sync_playwright

print("[START] import_to_mysql_v2.py beginning execution...")

# --- Load configuration from .env ---
ENV_PATH = '/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/.env'
print(f"[CONFIG] Loading environment from {ENV_PATH}")
load_dotenv(dotenv_path=ENV_PATH)

DB_CONFIG = {
    'host':               os.getenv('DB_HOST'),
    'user':               os.getenv('DB_USER'),
    'password':           os.getenv('DB_PASS'),
    'database':           os.getenv('DB_NAME'),
    'connection_timeout': 300,
    'autocommit':         False,
}
ASSOCIATE_TAG = os.getenv('ASSOCIATE_TAG')
print(f"[CONFIG] DB host={DB_CONFIG['host']}, DB name={DB_CONFIG['database']}, Associate Tag={ASSOCIATE_TAG}")

# --- Paths ---
BASE_DIR = '/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/'
CSV_PATH = os.path.join(BASE_DIR, 'cron_promo_page.csv')
print(f"[SETUP] CSV path set to {CSV_PATH}")

# --- Helper functions ---
def parse_datetime(dt_str):
    """
    Remove timezone suffix and parse 'Apr 30, 2025 at 01:00 PM PDT' into datetime.
    """
    dt_clean = dt_str.rsplit(' ', 1)[0]
    return datetime.strptime(dt_clean, '%b %d, %Y at %I:%M %p')


def get_connection():
    print("[DB] Establishing MySQL connection...")
    conn = mysql.connector.connect(**DB_CONFIG)
    print("[DB] Connection established")
    return conn


def flush_batch(conn, cursor, rows):
    """
    Insert a batch of rows with retry logic and reconnect on failure.
    """
    print(f"[DB] Flushing batch of {len(rows)} rows to database...")
    sql = (
        "INSERT INTO amazon_promos ("
        "url, is_multi_item, category, discount_pct, brand, asin, code, start_dt, end_dt, "
        "title, image_url, affiliate_url, price_original, rating_stars, reviews_count, sold_last_30d) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
    )
    attempts = 0
    while attempts < 3:
        try:
            conn.ping(reconnect=True, attempts=3, delay=5)
            cursor.executemany(sql, rows)
            conn.commit()
            print(f"[DB] Successfully appended {len(rows)} rows.")
            return
        except OperationalError as err:
            attempts += 1
            print(f"[DB][Attempt {attempts}] Lost connection: {err}. Reconnecting...")
            try:
                conn.close()
            except:
                pass
            time.sleep(5)
            conn = get_connection()
            cursor = conn.cursor()
    raise RuntimeError(f"[DB] Failed to insert batch after {attempts} attempts.")

# --- Main import function ---
def import_csv():
    print("[MAIN] Starting import_csv process...")
    conn = get_connection()
    cursor = conn.cursor()
    print("[DB] Fetching existing URLs for deduplication...")
    cursor.execute("SELECT url FROM amazon_promos")
    existing_urls = {row[0] for row in cursor.fetchall()}
    print(f"[DB] Found {len(existing_urls)} existing URLs.")

    batch_rows = []
    processed = 0
    batch_count = 0
    BATCH_SIZE = 15

    print("[BROWSER] Launching headless browser...")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        print("[BROWSER] Browser launched and page created.")

        print(f"[FILE] Opening CSV file {CSV_PATH}")
        with open(CSV_PATH, newline='', encoding='utf8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                url = row.get('promo_url', '').strip()
                if not url:
                    print("[SKIP] Empty URL encountered, skipping row.")
                    continue
                if url in existing_urls:
                    print(f"[SKIP] URL already exists, skipping: {url}")
                    continue

                print(f"[PROCESS] Processing URL: {url}")

                # Static CSV fields
                category = row.get('category', '').strip()
                discount = row.get('discount_percent', '').strip() or None
                brand    = row.get('company', '').strip()
                code     = row.get('promo_code', '').strip()
                start_dt = parse_datetime(row['start_date']) if row.get('start_date') else None
                end_dt   = parse_datetime(row['end_date'])   if row.get('end_date')   else None

                print(f"[NAVIGATE] Loading promo page...")
                page.goto(url, timeout=30000)
                time.sleep(2)

                # Scrape stars_rating from promo page
                stars_el = page.query_selector('i.reviewStars span.a-icon-alt')
                stars_text = stars_el.inner_text().strip() if stars_el else None
                rating_stars = float(stars_text) if stars_text else None
                print(f"[SCRAPE] rating_stars = {rating_stars}")

                # Scrape reviews_count from promo page
                reviews_el = page.query_selector('span.reviewCount.small-left-margin')
                reviews_text = reviews_el.inner_text().strip() if reviews_el else None
                reviews_count = int(re.sub(r'\D', '', reviews_text)) if reviews_text else None
                print(f"[SCRAPE] reviews_count = {reviews_count}")

                # Build affiliate_url
                affiliate_url = f"{url}?tag={ASSOCIATE_TAG}"

                # Scrape title
                title_el = page.query_selector('a.titleLink span.a-truncate-cut')
                title = title_el.inner_text().strip() if title_el else ''

                # Scrape image URL
                img_el = page.query_selector('a.imageLink img')
                image_url = img_el.get_attribute('src') if img_el else ''

                # Scrape original price
                price_el = page.query_selector('span.a-price.price span.a-offscreen')
                raw_price = price_el.inner_text().strip() if price_el else ''
                price_original = raw_price.replace('$', '').strip() or None

                # Determine multi-item flag
                items = page.query_selector_all('div.gridItem')
                is_multi = len(items) > 1
                print(f"[SCRAPE] is_multi_item = {is_multi}")

                sold_last_30d = None  # Ignored for now

                # Add to batch
                batch_rows.append((
                    url, is_multi, category, discount, brand, None,
                    code, start_dt, end_dt, title, image_url,
                    affiliate_url, price_original, rating_stars,
                    reviews_count, sold_last_30d
                ))
                existing_urls.add(url)
                processed += 1
                batch_count += 1
                print(f"[BATCH] Queued row {processed} (batch size now {batch_count}).")

                # Random delay every 15 rows
                if processed % 15 == 0:
                    delay = random.uniform(0.5, 2.5)
                    print(f"[DELAY] Processed {processed}, sleeping {delay:.1f}s...")
                    time.sleep(delay)

                # Flush batch if size reached
                if batch_count >= BATCH_SIZE:
                    flush_batch(conn, cursor, batch_rows)
                    batch_rows = []
                    batch_count = 0

        browser.close()
        print("[BROWSER] Browser closed.")

    # Final flush
    if batch_rows:
        flush_batch(conn, cursor, batch_rows)

    cursor.close()
    conn.close()
    print(f"[END] import_to_mysql_v2.py completed. Total processed: {processed}")


if __name__ == '__main__':
    import_csv()
