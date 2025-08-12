#!/usr/bin/env python3
"""
get_asins_light_v3.py

A lightweight and fast asynchronous script to extract all product ASINs from a
list of Amazon URLs. This version incorporates delays, lower concurrency, and
explicitly filters out a known, unwanted ASIN from the results.

- Input: A CSV file named 'input.csv' with a 'promo_url' column.
- Action: Processes URLs in parallel, scrapes all unique ASINs from each page.
- Output: A new timestamped CSV with two columns: 'promo_url' and 'asin_signature'.
"""

from __future__ import annotations
import asyncio
import csv
import random
from datetime import datetime
from playwright.async_api import async_playwright, Page, Browser

# --- CONFIGURATION ---
MAX_CONCURRENT_TASKS = 4
INPUT_CSV_NAME = "cron_promo_page.csv"
OUTPUT_CSV_NAME_PREFIX = "output_asins_v3"
# A set of ASINs to always exclude from the final signature.
ASINS_TO_EXCLUDE = {"B07984JN3L"}
# --------------------

# A list of browser user agents to rotate through
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
]


async def extract_asins_from_page(page: Page) -> list[str]:
    """
    Executes JavaScript on the page to find all unique ASINs.
    It looks for ASINs in 'data-asin' attributes and in product URLs.
    """
    asins = await page.evaluate(r"""
    () => {
        const asinSet = new Set();
        const asinRegex = /^[A-Z0-9]{10}$/;

        // 1. Find ASINs in `data-asin` attributes
        document.querySelectorAll('[data-asin]').forEach(el => {
            const asin = el.dataset.asin;
            if (asin && asinRegex.test(asin)) {
                asinSet.add(asin);
            }
        });

        // 2. Find ASINs in hrefs (e.g., /dp/B012345678)
        document.querySelectorAll('a[href]').forEach(a => {
            const match = a.href.match(/\/(dp|gp\/product)\/([A-Z0-9]{10})/);
            if (match && match[2]) {
                asinSet.add(match[2]);
            }
        });

        return Array.from(asinSet);
    }
    """)
    return asins


async def process_url_task(
    sem: asyncio.Semaphore, promo_url: str, browser: Browser
) -> dict:
    """
    The main task for each URL: navigates, extracts ASINs, and formats the result.
    Uses a semaphore to limit concurrency and adds a random delay.
    """
    async with sem:  # Wait for a free slot before starting
        # Add a random delay to appear more human-like
        await asyncio.sleep(random.uniform(2, 5))  # Pauses for a random 2 to 5 seconds

        print(f"[TASK START] Processing: {promo_url}")
        context = None
        try:
            # Create an isolated browser context for this task
            context = await browser.new_context(user_agent=random.choice(USER_AGENTS))
            page = await context.new_page()

            # Block images and CSS for speed
            await page.route(
                "**/*",
                lambda route: asyncio.create_task(
                    route.abort()
                    if route.request.resource_type in ("image", "stylesheet", "font")
                    else route.continue_()
                ),
            )

            await page.goto(promo_url, wait_until="domcontentloaded", timeout=60000)

            asins = await extract_asins_from_page(page)

            # --- KEY CHANGE: Filter out the unwanted ASINs ---
            if asins:
                asins = [asin for asin in asins if asin not in ASINS_TO_EXCLUDE]
            # ---------------------------------------------------

            if asins:
                # Sort ASINs and join into the final signature string
                asins.sort()
                signature = ",".join(asins)
            else:
                signature = "N/A"

            await context.close()
            return {"promo_url": promo_url, "asin_signature": signature}

        except Exception as e:
            print(f"[ERROR] Failed to process {promo_url}: {e}")
            if context:
                await context.close()
            # Return a result indicating failure for this URL
            return {"promo_url": promo_url, "asin_signature": "ERROR_FAILED_TO_SCRAPE"}


async def main():
    """Main function to orchestrate the scraping process."""
    # Read URLs from the input CSV
    try:
        with open(INPUT_CSV_NAME, mode="r", newline="", encoding="utf-8") as infile:
            reader = csv.DictReader(infile)
            if reader.fieldnames is None or "promo_url" not in reader.fieldnames:
                print(
                    f"[ERROR] Input CSV '{INPUT_CSV_NAME}' must have a 'promo_url' column."
                )
                return
            urls_to_process = [row["promo_url"] for row in reader]
    except FileNotFoundError:
        print(f"[ERROR] Input file not found: '{INPUT_CSV_NAME}'")
        return

    print(
        f"[START] Found {len(urls_to_process)} URLs. Starting parallel scrape with {MAX_CONCURRENT_TASKS} concurrent tasks."
    )
    start_time = datetime.now()

    # The semaphore limits how many tasks can run at once
    sem = asyncio.Semaphore(MAX_CONCURRENT_TASKS)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        # Create all tasks to be run
        tasks = [process_url_task(sem, url, browser) for url in urls_to_process]
        # Run them all concurrently and wait for results
        results = await asyncio.gather(*tasks)
        await browser.close()

    # Prepare for CSV output
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_filename = f"{OUTPUT_CSV_NAME_PREFIX}_{timestamp}.csv"
    output_fieldnames = ["promo_url", "asin_signature"]

    with open(output_filename, "w", newline="", encoding="utf-8") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=output_fieldnames)
        writer.writeheader()
        writer.writerows(results)

    end_time = datetime.now()
    print("-" * 50)
    print("[COMPLETE] Scraping finished.")
    print(f"Results saved to: {output_filename}")
    print(
        f"Total execution time: {(end_time - start_time).total_seconds():.2f} seconds."
    )


if __name__ == "__main__":
    asyncio.run(main())
