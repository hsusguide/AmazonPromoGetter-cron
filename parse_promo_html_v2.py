#!/usr/bin/env python3
"""
parse_promo_html.py

Parses the saved Amazon promo HTML into a CSV.
All file paths point to the cron/ subdirectory.
"""
import re
import csv
from bs4 import BeautifulSoup

# --- Configuration ---
BASE_DIR = '/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/'
HTML_PATH = BASE_DIR + 'cron_promo_page.html'
CSV_PATH  = BASE_DIR + 'cron_promo_page.csv'


def parse_promos():
    # Load and parse the HTML
    with open(HTML_PATH, 'r', encoding='utf8') as f:
        soup = BeautifulSoup(f, 'lxml')

    # Find the promotions container
    container = soup.find('div', id='ac-promohub-mpc-content')
    if not container:
        print(f"Error: could not find promotions container 'ac-promohub-mpc-content' in {HTML_PATH}")
        return

    # Each promo is a promotion-row / search-result-item
    rows = container.select('div.promotion-row.search-result-item')
    data = []
    initial_start = None

    for row in rows:
        # 1) URL & full promo text
        link_tag = row.select_one('.promo-desc a.a-link-normal')
        promo_url  = link_tag['href'] if link_tag else ''
        promo_text = link_tag.get_text(strip=True) if link_tag else ''

        # 2) Category
        cat_tag = row.select_one('.promo-category')
        category = cat_tag.get_text(strip=True) if cat_tag else ''

        # 3) Discount %, Company, Code
        discount_match = re.search(r'Save\s*([0-9.]+)%', promo_text)
        discount_percent = discount_match.group(1) if discount_match else ''

        # allow multi-word company names
        company_match = re.search(r'products from (.*?) with', promo_text)
        company = company_match.group(1) if company_match else ''

        code_match = re.search(r'promo code ([A-Z0-9]+)', promo_text)
        promo_code = code_match.group(1) if code_match else ''

        # 4) Start / End Dates
        date_tag = row.select_one('.promo-date-range')
        date_text = date_tag.get_text(separator=' ', strip=True) if date_tag else ''

        start_match = re.search(r'Start Date:\s*(.*?)\s*\|', date_text)
        start_date = start_match.group(1).strip() if start_match else ''

        end_match = re.search(r'End Date:\s*(.*)', date_text)
        end_date = end_match.group(1).strip() if end_match else ''

        # Initialize or break on change
        if initial_start is None:
            initial_start = start_date
        elif not start_date or start_date != initial_start:
            break

        data.append([
            promo_url,
            category,
            discount_percent,
            company,
            promo_code,
            start_date,
            end_date
        ])

    # Write out the CSV (overwrite mode)
    with open(CSV_PATH, 'w', newline='', encoding='utf8') as csvfile:
        writer = csv.writer(csvfile)
        # Header row
        writer.writerow([
            'promo_url',
            'category',
            'discount_percent',
            'company',
            'promo_code',
            'start_date',
            'end_date'
        ])
        # Data rows
        for row_vals in data:
            writer.writerow(row_vals)

    print(f"Wrote {len(data)} rows to {CSV_PATH}")


if __name__ == '__main__':
    parse_promos()
