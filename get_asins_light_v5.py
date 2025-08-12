#!/usr/bin/env python3
"""
get_asins_light_v5.py

This script enhances v4 by checking the page's HTTP status code to distinguish
between a page with no ASINs (N/A) and a page that failed to load (ERROR).

- Input: A CSV file named 'cron_promo_page.csv'.
- Action: Processes URLs in parallel, scrapes ASINs, and generates affiliate URLs.
- Output: A new timestamped CSV with detailed status in the 'asin_signature'.
"""
from __future__ import annotations
import asyncio
import os
import csv
import random
from datetime import datetime
from dotenv import load_dotenv
from playwright.async_api import async_playwright, Page, Browser

# --- CONFIGURATION ---
# Stable MAX_CONCURRENT_TASKS = 6
MAX_CONCURRENT_TASKS = 6
INPUT_CSV_NAME = "cron_promo_page.csv"
OUTPUT_CSV_NAME_PREFIX = "output_asins_v5"
# The name of the variable in your .env file
STORE_ID_ENV_VAR = "PAAPI_PARTNER_TAG"
ASINS_TO_EXCLUDE = {"B07984JN3L"}
# --------------------

# A list of browser user agents to rotate through
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
]

def append_affiliate_tag(url: str, tag: str) -> str:
    """Appends an affiliate tag to a URL, handling existing query parameters."""
    if not tag or not url:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}tag={tag}"

async def extract_asins_from_page(page: Page) -> list[str]:
    """Executes JavaScript on the page to find all unique ASINs."""
    asins = await page.evaluate(r"""
    () => {
        const asinSet = new Set();
        const asinRegex = /^[A-Z0-9]{10}$/;
        document.querySelectorAll('[data-asin]').forEach(el => {
            const asin = el.dataset.asin;
            if (asin && asinRegex.test(asin)) asinSet.add(asin);
        });
        document.querySelectorAll('a[href]').forEach(a => {
            const match = a.href.match(/\/(dp|gp\/product)\/([A-Z0-9]{10})/);
            if (match && match[2]) asinSet.add(match[2]);
        });
        return Array.from(asinSet);
    }
    """)
    return asins

async def process_url_task(sem: asyncio.Semaphore, original_row: dict, tag: str, browser: Browser) -> dict:
    """
    The main task for each URL. Processes the entire row from the input file.
    """
    async with sem:
        await asyncio.sleep(random.uniform(2, 5))

        promo_url = original_row.get("promo_url", "")
        output_row = original_row.copy()
        output_row["affiliate_url"] = append_affiliate_tag(promo_url, tag) # Generate affiliate URL regardless

        if not promo_url:
            output_row["asin_signature"] = "N/A"
            return output_row

        print(f"[TASK START] Processing: {promo_url}")
        context = None
        try:
            context = await browser.new_context(user_agent=random.choice(USER_AGENTS))
            page = await context.new_page()
            await page.route("**/*", lambda route: asyncio.create_task(route.abort() if route.request.resource_type in ("image", "stylesheet", "font") else route.continue_()))
            
            # --- KEY CHANGE: Capture the response to check its status ---
            response = await page.goto(promo_url, wait_until="domcontentloaded", timeout=60000)

            # Check if the page loaded successfully (e.g., not a 404 or 503 error)
            if not response or not response.ok:
                status = response.status if response else "NO_RESPONSE"
                print(f"[WARN] Page for {promo_url} returned status {status}.")
                output_row["asin_signature"] = f"ERROR_HTTP_{status}"
                await context.close()
                return output_row
            # ----------------------------------------------------------------

            asins = await extract_asins_from_page(page)
            if asins:
                asins = [asin for asin in asins if asin not in ASINS_TO_EXCLUDE]

            output_row["asin_signature"] = ",".join(sorted(asins)) if asins else "N/A"

            await context.close()
            return output_row
        except Exception as e:
            print(f"[ERROR] Failed to process {promo_url}: {e}")
            if context:
                await context.close()
            output_row["asin_signature"] = "ERROR_UNHANDLED_EXCEPTION"
            return output_row

async def main():
    """Main function to orchestrate the scraping process."""
    load_dotenv() # Load variables from .env file
    store_id = os.getenv(STORE_ID_ENV_VAR)
    if not store_id:
        print(f"[ERROR] Affiliate tag not found. Please set {STORE_ID_ENV_VAR} in your .env file.")
        return

    try:
        with open(INPUT_CSV_NAME, mode='r', newline='', encoding='utf-8') as infile:
            reader = csv.DictReader(infile)
            input_fieldnames = reader.fieldnames or []
            if 'promo_url' not in input_fieldnames:
                print(f"[ERROR] Input CSV '{INPUT_CSV_NAME}' must have a 'promo_url' column.")
                return
            rows_to_process = list(reader)
    except FileNotFoundError:
        print(f"[ERROR] Input file not found: '{INPUT_CSV_NAME}'")
        return

    print(f"[START] Found {len(rows_to_process)} rows. Starting parallel scrape with {MAX_CONCURRENT_TASKS} concurrent tasks.")
    start_time = datetime.now()
    sem = asyncio.Semaphore(MAX_CONCURRENT_TASKS)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        tasks = [process_url_task(sem, row, store_id, browser) for row in rows_to_process]
        results = await asyncio.gather(*tasks)
        await browser.close()

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    output_filename = f"{OUTPUT_CSV_NAME_PREFIX}_{timestamp}.csv"
    output_fieldnames = list(input_fieldnames) + ["affiliate_url", "asin_signature"]

    with open(output_filename, "w", newline="", encoding="utf-8") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=output_fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)

    end_time = datetime.now()
    print("-" * 50)
    print("[COMPLETE] Scraping finished.")
    print(f"Results saved to: {output_filename}")
    print(f"Total execution time: {(end_time - start_time).total_seconds():.2f} seconds.")

if __name__ == "__main__":
    asyncio.run(main())