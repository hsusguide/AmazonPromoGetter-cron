#!/usr/bin/env python3
"""
parse_promo_html_v3.py

Parses a given Amazon promo HTML file into a specified CSV file.
This version accepts input and output file paths as command-line arguments.
"""
import re
import csv
import argparse
import pathlib
from bs4 import BeautifulSoup, Tag
from bs4.element import PageElement

def parse_promos(html_path, csv_path):
    """
    Parses the HTML file and writes the extracted promo data to a CSV file.

    Args:
        html_path (pathlib.Path): The path to the input HTML file.
        csv_path (pathlib.Path): The path to the output CSV file.
    """
    try:
        # Load and parse the HTML using the provided path
        with open(html_path, 'r', encoding='utf8') as f:
            soup = BeautifulSoup(f, 'lxml')

        # Find the promotions container
        container: PageElement | None = soup.find('div', id='ac-promohub-mpc-content')
        if not container:
            print(f"Error: could not find promotions container 'ac-promohub-mpc-content' in {html_path}")
            return
        assert isinstance(container, Tag)

        # Each promo is a promotion-row / search-result-item
        # Each promo is a promotion-row / search-result-item
        rows = container.select('div.promotion-row.search-result-item')
        data = []
        initial_start = None

        for row in rows:
            link_tag = row.select_one('.promo-desc a.a-link-normal')
            promo_url  = link_tag['href'] if link_tag else ''
            promo_text = link_tag.get_text(strip=True) if link_tag else ''

            cat_tag = row.select_one('.promo-category')
            category = cat_tag.get_text(strip=True) if cat_tag else ''

            discount_match = re.search(r'Save ([\d\.]+)%', promo_text)
            discount_percent = discount_match.group(1) if discount_match else ''

            company_match = re.search(r'from ([\w\s-]+) with', promo_text)
            company = company_match.group(1).strip() if company_match else ''

            code_match = re.search(r'promo code ([A-Z0-9]+)', promo_text)
            promo_code = code_match.group(1) if code_match else ''

            date_tag = row.select_one('.promo-date-range')
            date_text = date_tag.get_text(separator=' ', strip=True) if date_tag else ''

            start_match = re.search(r'Start Date:\s*(.*?)\s*\|', date_text)
            start_date = start_match.group(1).strip() if start_match else ''

            end_match = re.search(r'End Date:\s*(.*)', date_text)
            end_date = end_match.group(1).strip() if end_match else ''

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

        # Write out the CSV to the provided path
        with open(csv_path, 'w', newline='', encoding='utf8') as csvfile:
            writer = csv.writer(csvfile)
            writer.writerow(['promo_url', 'category', 'discount_percent', 'company', 'promo_code', 'start_date', 'end_date'])
            writer.writerows(data)
        
        print(f"Successfully parsed {len(data)} rows from '{html_path.name}' to '{csv_path.name}'.")

    except FileNotFoundError:
        print(f"Error: Input file not found at {html_path}")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")

def main():
    """
    Main function to handle command-line arguments and start the parsing process.
    """
    parser = argparse.ArgumentParser(description="Parse an Amazon promo HTML file to a CSV.")
    parser.add_argument("--input-file", type=pathlib.Path, required=True, help="Path to the input HTML file.")
    parser.add_argument("--output-file", type=pathlib.Path, required=True, help="Path for the output CSV file.")
    args = parser.parse_args()

    parse_promos(args.input_file, args.output_file)

if __name__ == '__main__':
    main()
