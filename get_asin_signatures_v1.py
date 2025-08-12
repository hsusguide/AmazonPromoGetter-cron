#!/usr/bin/env python3
"""
get_asin_signatures_v1.py

This script reads a list of promo URLs from a given input CSV file, scrapes the
ASINs from each URL in parallel, and writes the results to a specified
output CSV file.

This version has been refactored to accept input and output file paths as
command-line arguments for better integration into automated pipelines.

Example Usage:
python3 get_asin_signatures_v1.py \
    --input-file /path/to/your/input.csv \
    --output-file /path/to/your/output.csv
"""
from __future__ import annotations
import asyncio
import os
import csv
import random
import argparse
import pathlib
from datetime import datetime
from dotenv import load_dotenv
from playwright.async_api import async_playwright, Page, Browser

# --- CONFIGURATION (Remains hardcoded as requested) ---
MAX_CONCURRENT_TASKS = 6
STORE_ID_ENV_VAR = "PAAPI_PARTNER_TAG"
ASINS_TO_EXCLUDE = {"B07984JN3L"}
# ----------------------------------------------------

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
        output_row["affiliate_url"] = append_affiliate_tag(promo_url, tag)

        if not promo_url:
            output_row["asin_signature"] = "N/A"
            return output_row

        print(f"[TASK START] Processing: {promo_url}")
        context = None
        try:
            context = await browser.new_context(user_agent=random.choice(USER_AGENTS))
            page = await context.new_page()
            await page.route("**/*", lambda route: asyncio.create_task(route.abort() if route.request.resource_type in ("image", "stylesheet", "font") else route.continue_()))
            
            response = await page.goto(promo_url, wait_until="domcontentloaded", timeout=60000)

            if not response or not response.ok:
                status = response.status if response else "NO_RESPONSE"
                print(f"[WARN] Page for {promo_url} returned status {status}.")
                output_row["asin_signature"] = f"ERROR_HTTP_{status}"
                await context.close()
                return output_row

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

async def run_scraper(input_path: pathlib.Path, output_path: pathlib.Path):
    """Main function to orchestrate the scraping process."""
    load_dotenv()
    store_id = os.getenv(STORE_ID_ENV_VAR)
    if not store_id:
        print(f"[ERROR] Affiliate tag not found. Please set {STORE_ID_ENV_VAR} in your .env file.")
        return

    try:
        with open(input_path, mode='r', newline='', encoding='utf-8') as infile:
            reader = csv.DictReader(infile)
            input_fieldnames = reader.fieldnames or []
            if 'promo_url' not in input_fieldnames:
                print(f"[ERROR] Input CSV '{input_path.name}' must have a 'promo_url' column.")
                return
            rows_to_process = list(reader)
    except FileNotFoundError:
        print(f"[ERROR] Input file not found: '{input_path}'")
        return

    print(f"[START] Found {len(rows_to_process)} rows. Starting parallel scrape with {MAX_CONCURRENT_TASKS} concurrent tasks.")
    start_time = datetime.now()
    sem = asyncio.Semaphore(MAX_CONCURRENT_TASKS)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        tasks = [process_url_task(sem, row, store_id, browser) for row in rows_to_process]
        results = await asyncio.gather(*tasks)
        await browser.close()

    # Define output columns, ensuring new ones are added
    output_fieldnames = list(input_fieldnames)
    if "affiliate_url" not in output_fieldnames:
        output_fieldnames.append("affiliate_url")
    if "asin_signature" not in output_fieldnames:
        output_fieldnames.append("asin_signature")

    with open(output_path, "w", newline="", encoding="utf-8") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=output_fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)

    end_time = datetime.now()
    print("-" * 50)
    print("[COMPLETE] Scraping finished.")
    print(f"Results saved to: {output_path}")
    print(f"Total execution time: {(end_time - start_time).total_seconds():.2f} seconds.")

def main():
    """Sets up command-line argument parsing."""
    parser = argparse.ArgumentParser(
        description="Scrape ASINs from a list of URLs in a CSV file.",
        formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--input-file",
        type=pathlib.Path,
        required=True,
        help="Path to the input CSV file containing a 'promo_url' column."
    )
    parser.add_argument(
        "--output-file",
        type=pathlib.Path,
        required=True,
        help="Path where the output CSV file will be saved."
    )
    args = parser.parse_args()
    
    # Run the main async function
    asyncio.run(run_scraper(args.input_file, args.output_file))


if __name__ == "__main__":
    main()
