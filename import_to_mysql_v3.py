#!/usr/bin/env python3
"""
import_to_mysql_v3.py

Reads cron_promo_page.csv, scrapes each promo URL for details, and upserts into the amazon_promos table on Hostinger.
Optimized for faster page loads by blocking unneeded resources, batching every 15 rows with randomized delays,
deduplication both via existing DB URLs and content-based ASIN signatures, and extraction of stars and review
counts directly from the promo page.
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

print("[START] import_to_mysql_v3.py beginning execution...")

# --- Load configuration ---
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
print(f"[CONFIG] DB host={DB_CONFIG['host']} database={DB_CONFIG['database']} tag={ASSOCIATE_TAG}")

# --- File paths ---
BASE_DIR = '/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/'
CSV_PATH = os.path.join(BASE_DIR, 'cron_promo_page.csv')
print(f"[SETUP] CSV path: {CSV_PATH}")

# --- Helpers ---
def parse_datetime(dt_str):
    # Strip timezone and parse 'Apr 30, 2025 at 01:00 PM PDT'
    dt_clean = dt_str.rsplit(' ', 1)[0]
    return datetime.strptime(dt_clean, '%b %d, %Y at %I:%M %p')


def get_connection():
    print("[DB] Establishing MySQL connection...")
    conn = mysql.connector.connect(**DB_CONFIG)
    print("[DB] Connection established")
    return conn


def flush_batch(conn, cursor, rows):
    print(f"[DB] Flushing {len(rows)} rows...")
    sql = (
        "INSERT INTO amazon_promos ("
        "url, is_multi_item, category, discount_pct, brand, code, start_dt, end_dt, "
        "title, image_url, affiliate_url, price_original, rating_stars, reviews_count) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
    )
    attempts = 0
    while attempts < 3:
        try:
            conn.ping(reconnect=True, attempts=3, delay=5)
            cursor.executemany(sql, rows)
            conn.commit()
            print(f"[DB] Inserted batch of {len(rows)} rows.")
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
    raise RuntimeError(f"Failed to insert batch after {attempts} attempts.")

# --- Main importer ---
def import_csv():
    print("[MAIN] import_csv starting...")
    conn = get_connection()
    cursor = conn.cursor()

    # Fetch existing URLs for dedupe
    cursor.execute("SELECT url FROM amazon_promos")
    existing_urls = {row[0] for row in cursor.fetchall()}
    print(f"[DB] {len(existing_urls)} existing URLs loaded")

    # In-memory ASIN-signature dedupe
    seen_signatures = set()

    batch_rows = []
    processed = 0
    batch_count = 0
    BATCH_SIZE = 15

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        # Block images/fonts/styles for speed
        page.route("**/*", lambda r, req: r.abort() if req.resource_type in ["stylesheet","font"] else r.continue_())
        page.set_default_navigation_timeout(30000)
        print("[BROWSER] Launched with resource blocking")

        with open(CSV_PATH, newline='', encoding='utf8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                url = row.get('promo_url','').strip()
                if not url:
                    print("[SKIP] empty URL")
                    continue
                if url in existing_urls:
                    print(f"[SKIP] URL exists: {url}")
                    continue

                print(f"[PROCESS] {url}")
                # Static fields
                category = row.get('category','').strip()
                discount = row.get('discount_percent','').strip() or None
                brand    = row.get('company','').strip()
                code     = row.get('promo_code','').strip()
                start_dt = parse_datetime(row['start_date']) if row.get('start_date') else None
                end_dt   = parse_datetime(row['end_date'])   if row.get('end_date')   else None

                # Load promo page
                page.goto(url, wait_until='domcontentloaded')
                time.sleep(1)

                # Scrape stars & reviews
                stars_el = page.query_selector('i.reviewStars span.a-icon-alt')
                rating_stars = float(stars_el.inner_text().strip()) if stars_el else None
                reviews_el = page.query_selector('span.reviewCount.small-left-margin')
                reviews_count = int(re.sub(r'\D','', reviews_el.inner_text())) if reviews_el else None
                print(f"[SCRAPE] stars={rating_stars}, reviews={reviews_count}")

                # Detect multi-item and signature
                                # Detect promo items in the grid
                # Changed to match actual gridItem elements
                items = page.query_selector_all('div.gridItem')
                is_multi = len(items) > 1
                container = items[0] if is_multi else page
                # Build ASIN signature
                asin_list = []
                for itm in items:
                    link = itm.query_selector('a.imageLink')
                    href = link.get_attribute('href') if link else ''
                    m = re.search(r'/dp/([A-Z0-9]{10})', href)
                    if m: asin_list.append(m.group(1))
                signature = tuple(sorted(asin_list))
                if signature and signature in seen_signatures:
                    print(f"[SKIP] duplicate signature={signature}")
                    continue
                seen_signatures.add(signature)
                print(f"[SCRAPE] is_multi={is_multi}, signature={signature}")

                # Affiliate URL logic
                if is_multi:
                    affiliate_url = f"{url}?tag={ASSOCIATE_TAG}"
                else:
                    link_el = container.query_selector('a.titleLink')
                    href = link_el.get_attribute('href') if link_el else ''
                    if href.startswith('http'):
                        affiliate_url = f"{href}&tag={ASSOCIATE_TAG}"
                    elif href:
                        affiliate_url = f"https://www.amazon.com{href}&tag={ASSOCIATE_TAG}"
                    else:
                        affiliate_url = f"{url}?tag={ASSOCIATE_TAG}"
                print(f"[SCRAPE] affiliate_url={affiliate_url}")

                # Scrape title, image, price
                title_el = container.query_selector('a.titleLink span.a-truncate-cut')
                title = title_el.inner_text().strip() if title_el else ''
                img_el = container.query_selector('a.imageLink img')
                image_url = img_el.get_attribute('src') if img_el else ''
                price_el = container.query_selector('span.a-price .a-offscreen')
                raw_price = price_el.inner_text().strip() if price_el else ''
                price_original = raw_price.replace('$','').strip() or None
                print(f"[SCRAPE] title='{title[:30]}...', price={price_original}")

                # Queue row
                batch_rows.append((
                    url, is_multi, category, discount, brand, code,
                    start_dt, end_dt, title, image_url,
                    affiliate_url, price_original, rating_stars, reviews_count
                ))
                existing_urls.add(url)
                processed += 1
                batch_count += 1
                print(f"[BATCH] queued {processed} (batch={batch_count})")

                # Throttling & flush
                if processed % BATCH_SIZE == 0:
                    delay = random.uniform(0.5,2.5)
                    print(f"[DELAY] sleeping {delay:.1f}s")
                    time.sleep(delay)
                if batch_count >= BATCH_SIZE:
                    flush_batch(conn, cursor, batch_rows)
                    batch_rows=[]; batch_count=0

        browser.close()
        print("[BROWSER] closed")

    # Final flush
    if batch_rows:
        flush_batch(conn, cursor, batch_rows)

    cursor.close()
    conn.close()
    print(f"[END] Completed. total processed={processed}")

if __name__ == '__main__':
    import_csv()
