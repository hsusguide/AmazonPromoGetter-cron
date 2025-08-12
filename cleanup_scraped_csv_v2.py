#!/usr/bin/env python3
"""
cleanup_scraped_csv.py (v4)

Reads a CSV file (provided as a command-line argument).
For rows with N/A in key columns, it visits the promo_url.
If a promo_url page indicates "All eligible products for this promotion are currently unavailable.",
the row is removed. Otherwise, it re-scrapes/validates data.
Complete rows are copied directly.
Output is written to a new CSV file in a 'CSV_OUTPUT' subdirectory.

Usage:
  python3 cleanup_scraped_csv.py <input_csv_file_path>
"""
import os
import csv
import argparse 
import re 
from datetime import datetime
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, Error as PlaywrightError

# Columns to check for "N/A" to trigger a URL visit and potential re-scrape.
COLUMNS_TO_CHECK_FOR_NA = ['title', 'image_url', 'price_original', 'rating_stars', 'reviews_count', 'asin_signature']
UNAVAILABLE_PROMO_TEXT = "All eligible products for this promotion are currently unavailable."

def scrape_page_if_available(page, url, tag):
    """
    Scrapes a single Amazon promo page for product details IF the promo is available.
    Returns a dictionary with scraped data or a status indicating unavailability.
    """
    print(f"[VISIT] Checking URL: {url}")
    try:
        page.goto(url, wait_until='networkidle', timeout=60000) 
    except PlaywrightError as e:
        print(f"[ERROR] Navigation failed for {url}: {e}")
        # Indicate scrape failure but not necessarily 'unavailable_promo'
        return {
            'status': 'scrape_failed_navigation',
            'title': 'N/A', 'image_url': 'N/A',
            'affiliate_url': f"{url}?tag={tag}" if tag else url,
            'price_original': 'N/A', 'rating_stars': 'N/A',
            'reviews_count': 'N/A', 'asin_signature': 'N/A',
        }

    # Check for "unavailable" message
    try:
        unavailable_locator = page.locator(f"span.productsUnavailableText:has-text('{UNAVAILABLE_PROMO_TEXT}')")
        if unavailable_locator.is_visible(timeout=5000): 
            print(f"[INFO] Promo at {url} is unavailable (message found: '{UNAVAILABLE_PROMO_TEXT}').")
            return {'status': 'unavailable_promo'} 
    except PlaywrightError:
        # If locator times out or other minor error, assume not visible and proceed.
        pass # Continue to scrape data

    # If not unavailable, proceed with normal scraping
    print(f"[SCRAPE] Promo available. Scraping data from: {url}")
    data = page.evaluate(r"""
    () => {
      const gridItems = Array.from(document.querySelectorAll('div.gridItem'));
      if (gridItems.length > 0) {
        const firstItem = gridItems[0];
        const asins = gridItems
          .map(item => item.querySelector('a.imageLink')?.href.match(/\/dp\/([A-Za-z0-9]{10})/)?.[1])
          .filter(Boolean); 

        return {
          asinSignature: asins.length > 0 ? asins.join(',') : 'N/A',
          href0: firstItem.querySelector('a.imageLink')?.getAttribute('href') || '',
          title: firstItem.querySelector('a.titleLink span.a-truncate-cut')?.textContent.trim() || 'N/A',
          imageUrl: firstItem.querySelector('a.imageLink img')?.getAttribute('src') || 'N/A',
          price: firstItem.querySelector('span.a-price .a-offscreen')?.textContent.trim() || 'N/A',
          rating: firstItem.querySelector('i.reviewStars span.a-icon-alt')?.textContent.split(' ')[0] || 'N/A',
          reviews: firstItem.querySelector('span.reviewCount.small-left-margin')?.textContent.trim().replace(/[,()]/g, '') || 'N/A'
        };
      }

      const asinMatch = window.location.pathname.match(/\/dp\/([A-Za-z0-9]{10})/);
      const productTitle = document.querySelector('#productTitle')?.textContent.trim();
      let priceText = 'N/A';
      const priceSelectors = [
          '#priceblock_ourprice', '#priceblock_dealprice', 
          'span.a-price[data-a-size="xl"] span.a-offscreen', 
          'span.a-price[data-a-size="m"] span.a-offscreen',
          'div[data-asin-price] span.a-offscreen', 
          '#corePrice_feature_div .a-offscreen',
          'span#price_inside_buybox.a-color-price'
      ];
      for (const selector of priceSelectors) {
          const priceElement = document.querySelector(selector);
          if (priceElement) {
              priceText = priceElement.textContent.trim();
              break;
          }
      }
      
      let imageUrl = 'N/A';
      const imageSelectors = [
          '#landingImage', '#imgTagWrapperId img', '#ivLargeImage img',
          '#main-image-container img', '.imgTagWrapper img'
      ];
       for (const selector of imageSelectors) {
          const imgElement = document.querySelector(selector);
          if (imgElement && imgElement.getAttribute('src')) {
              imageUrl = imgElement.getAttribute('src');
              break;
          }
      }
      if (imageUrl === 'N/A' && typeof window.getComputedStyle === 'function') {
        const imgTagWrapper = document.querySelector('#imgTagWrapperId');
        if (imgTagWrapper) {
            const bgImage = window.getComputedStyle(imgTagWrapper).getPropertyValue('background-image');
            if (bgImage && bgImage !== "none") {
                const urlMatch = bgImage.match(/url\("?(.+?)"?\)/);
                if (urlMatch && urlMatch[1]) imageUrl = urlMatch[1];
            }
        }
      }

      return {
        asinSignature: asinMatch ? asinMatch[1] : (document.querySelector('div[data-asin]')?.getAttribute('data-asin') || 'N/A'),
        href0: window.location.pathname, 
        title: productTitle || 'N/A',
        imageUrl: imageUrl,
        price: priceText,
        rating: document.querySelector('i.a-icon-star span.a-icon-alt')?.textContent.split(' ')[0] || 
                document.querySelector('#acrPopover')?.getAttribute('title')?.split(' ')[0] || 'N/A',
        reviews: document.querySelector('#acrCustomerReviewText')?.textContent.split(' ')[0].replace(/[,()]/g, '') || 'N/A'
      };
    }
    """)

    affiliate_url_base = f"https://www.amazon.com"
    asins_signature = data.get('asinSignature', 'N/A')
    asins_list = [] if asins_signature == 'N/A' else asins_signature.split(',')

    if len(asins_list) > 1: 
        affiliate_url_final = f"{url}?tag={tag}" if tag else url
    elif len(asins_list) == 1 and data.get('href0') and not data['href0'].startswith('http'):
        product_path = data['href0']
        if not product_path.startswith('/dp/'): 
             product_path = f"/dp/{asins_list[0]}"
        affiliate_url_final = f"{affiliate_url_base}{product_path}?tag={tag}" if tag else f"{affiliate_url_base}{product_path}"
    else: 
        affiliate_url_final = f"{url}?tag={tag}" if tag else url
        
    rating_stars = data.get('rating', 'N/A')
    reviews_count = data.get('reviews', 'N/A')

    return {
        'status': 'scrape_successful', # Indicate successful data scraping attempt
        'title': data.get('title', 'N/A'),
        'image_url': data.get('imageUrl', 'N/A'),
        'affiliate_url': affiliate_url_final,
        'price_original': data.get('price', 'N/A'),
        'rating_stars': rating_stars if rating_stars and rating_stars.replace('.', '', 1).isdigit() else 'N/A',
        'reviews_count': reviews_count if reviews_count and reviews_count.isdigit() else 'N/A',
        'asin_signature': asins_signature,
    }

def main():
    parser = argparse.ArgumentParser(description='Clean up a scraped Amazon promos CSV file.')
    parser.add_argument('input_csv', help='Path to the input CSV file to be cleaned.')
    args = parser.parse_args()

    load_dotenv()
    associate_tag = os.getenv('ASSOCIATE_TAG', 'shih-chiehhsu-20') 

    script_dir = os.path.dirname(os.path.abspath(__file__))
    input_csv_path = args.input_csv 

    output_dir = os.path.join(script_dir, 'CSV_OUTPUT')
    os.makedirs(output_dir, exist_ok=True)
    debug_dir = os.path.join(script_dir, 'debug') 
    os.makedirs(debug_dir, exist_ok=True)

    if not os.path.exists(input_csv_path):
        print(f"[ERROR] Input CSV file not found: {input_csv_path}")
        return

    try:
        with open(input_csv_path, mode='r', newline='', encoding='utf-8') as infile:
            reader = csv.DictReader(infile)
            fieldnames = reader.fieldnames
            if not fieldnames:
                print(f"[ERROR] CSV file '{input_csv_path}' is empty or has no header.")
                return
            rows = list(reader)
    except FileNotFoundError:
        print(f"[ERROR] Input CSV file not found: {input_csv_path}")
        return
    except Exception as e:
        print(f"[ERROR] Could not read CSV file {input_csv_path}: {e}")
        return

    print("[START] Processing CSV...")
    cleaned_rows = []
    rows_requiring_scrape = []

    # First pass: identify complete rows and rows needing a scrape
    for i, row in enumerate(rows):
        is_incomplete = False
        for col_key in COLUMNS_TO_CHECK_FOR_NA:
            if row.get(col_key, '').strip() == 'N/A':
                is_incomplete = True
                break
        
        current_promo_url = row.get('promo_url', '')
        if not current_promo_url or not current_promo_url.startswith('http'):
            print(f"[SKIP ROW {i+1}] Invalid or missing promo_url. Keeping original row data.")
            cleaned_rows.append(row) # Keep rows with bad URLs as they are
            continue

        if is_incomplete:
            print(f"[INFO ROW {i+1}] Marked for potential scrape (has N/A values): {current_promo_url}")
            rows_requiring_scrape.append(row)
        else:
            print(f"[INFO ROW {i+1}] Complete. Copying directly: {current_promo_url}")
            cleaned_rows.append(row) # Add complete rows directly

    # Process rows that were marked as incomplete
    if rows_requiring_scrape:
        print(f"\n[PLAYWRIGHT] Launching browser for {len(rows_requiring_scrape)} incomplete rows...")
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/98.0.4758.102 Safari/537.36"
            )
            page = context.new_page()
            
            page.route("**/*", lambda route: route.abort() 
                if route.request.resource_type in ("image", "stylesheet", "font", "media") 
                else route.continue_()
            )

            for i, row_to_scrape in enumerate(rows_requiring_scrape):
                current_promo_url = row_to_scrape.get('promo_url', '') # Should be valid here
                print(f"\nProcessing incomplete row {i+1}/{len(rows_requiring_scrape)}: {current_promo_url}")
                
                try:
                    scraped_result = scrape_page_if_available(page, current_promo_url, associate_tag)

                    if scraped_result.get('status') == 'unavailable_promo':
                        print(f"[REMOVE] Row for {current_promo_url} is unavailable. Removing from output.")
                        # Do not add this row to cleaned_rows
                    
                    elif scraped_result.get('status') == 'scrape_failed_navigation':
                        print(f"[KEEP N/A] Navigation failed for {current_promo_url}. Keeping original N/A values or defaults.")
                        # Keep original N/A values or add new ones if scrape fails badly
                        failed_row = row_to_scrape.copy()
                        for col_key_na in COLUMNS_TO_CHECK_FOR_NA: 
                            if col_key_na not in failed_row or not failed_row[col_key_na] or failed_row[col_key_na].strip() == '':
                                failed_row[col_key_na] = 'N/A'
                        if 'affiliate_url' not in failed_row or not failed_row['affiliate_url']:
                            failed_row['affiliate_url'] = f"{current_promo_url}?tag={associate_tag}" if associate_tag else current_promo_url
                        cleaned_rows.append(failed_row)

                    else: # 'scrape_successful' or other data-containing result
                        updated_row = row_to_scrape.copy() 
                        # Remove 'status' key before updating if it exists from scrape_page_if_available
                        scraped_data_for_update = {k: v for k, v in scraped_result.items() if k != 'status'}
                        updated_row.update(scraped_data_for_update) 
                        cleaned_rows.append(updated_row)
                        print(f"[UPDATED] Re-scraped and updated row for {current_promo_url}")

                        # Debug for all N/A data points (if page was available but scrape failed for data points)
                        all_na_scraped = all(
                            updated_row.get(key) == 'N/A' for key in 
                            ['title', 'image_url', 'price_original', 'rating_stars', 'reviews_count']
                        )
                        if all_na_scraped:
                            landed_url = page.url
                            print(f"[DEBUG] All-N/A data scrape for {current_promo_url}. Landed URL: {landed_url}")
                            
                            url_for_filename = current_promo_url.split('/')[-1].split('?')[0]
                            safe_filename = "".join([c if c.isalnum() else "_" for c in url_for_filename])
                            if not safe_filename: safe_filename = f"debug_page_incomplete_{i+1}"
                            debug_html_path = os.path.join(debug_dir, f"{safe_filename}.html")
                            
                            try:
                                with open(debug_html_path, 'w', encoding='utf-8') as f_debug:
                                    f_debug.write(page.content())
                                print(f"[DEBUG] Saved HTML content to {debug_html_path}")
                            except Exception as html_ex:
                                print(f"[DEBUG] Error saving HTML content: {html_ex}")

                except Exception as e:
                    print(f"[ERROR] Major exception during processing of {current_promo_url}: {e}")
                    failed_row_exc = row_to_scrape.copy()
                    for col_key_exc in COLUMNS_TO_CHECK_FOR_NA: 
                        if col_key_exc not in failed_row_exc or not failed_row_exc[col_key_exc] or failed_row_exc[col_key_exc].strip() == '':
                             failed_row_exc[col_key_exc] = 'N/A'
                    if 'affiliate_url' not in failed_row_exc or not failed_row_exc['affiliate_url']:
                        failed_row_exc['affiliate_url'] = f"{current_promo_url}?tag={associate_tag}" if associate_tag else current_promo_url
                    cleaned_rows.append(failed_row_exc)
                    print(f"[KEPT WITH N/A] Row for {current_promo_url} kept with N/A due to major error.")
            
            browser.close()
        print("[PLAYWRIGHT] Browser closed.")
    else:
        print("\n[INFO] No rows required scraping (all were initially complete or had invalid URLs).")


    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    output_csv_filename = f'scraped_promos_page_cleaned_{timestamp}.csv'
    output_csv_path = os.path.join(output_dir, output_csv_filename)

    print(f"\n[COMPLETE] Writing {len(cleaned_rows)} rows to {output_csv_path}")
    if cleaned_rows:
        all_fieldnames = list(fieldnames) 
        if cleaned_rows[0]: 
            for key_in_data in cleaned_rows[0].keys():
                 if key_in_data not in all_fieldnames:
                    all_fieldnames.append(key_in_data) 

        with open(output_csv_path, 'w', newline='', encoding='utf-8') as outfile:
            writer = csv.DictWriter(outfile, fieldnames=all_fieldnames, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(cleaned_rows)
        print(f"Successfully created {output_csv_path}")
    elif not rows: 
        print("Input CSV was empty. No output file created.")
    else: 
        print("All rows were removed or input was empty. No data to write to the output file.")
        with open(output_csv_path, 'w', newline='', encoding='utf-8') as outfile:
            writer = csv.DictWriter(outfile, fieldnames=fieldnames if fieldnames else [])
            writer.writeheader()
        print(f"Created an empty CSV with headers: {output_csv_path}")

if __name__ == '__main__':
    main()
