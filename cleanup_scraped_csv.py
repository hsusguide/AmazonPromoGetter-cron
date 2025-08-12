#!/usr/bin/env python3
"""
cleanup_scraped_csv.py

Reads a CSV file (provided as a command-line argument), identifies rows 
with "N/A" in specified columns, re-scrapes the promo_url for those rows, 
and writes the cleaned data to a new CSV file in a 'CSV_OUTPUT' subdirectory.

Usage:
  python3 cleanup_scraped_csv.py <input_csv_file_path>
"""
import os
import csv
import argparse 
from datetime import datetime
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, Error as PlaywrightError

# Columns to check for "N/A" to trigger a re-scrape
COLUMNS_TO_CHECK = ['title', 'image_url', 'price_original', 'rating_stars', 'reviews_count', 'asin_signature']

def scrape_page(page, url, tag):
    """
    Scrapes a single Amazon promo page for product details.
    """
    print(f"[SCRAPE] Attempting to scrape: {url}")
    try:
        page.goto(url, wait_until='networkidle', timeout=60000) 
    except PlaywrightError as e:
        print(f"[ERROR] Navigation failed for {url}: {e}")
        return {
            'title': 'N/A',
            'image_url': 'N/A',
            'affiliate_url': f"{url}?tag={tag}" if tag else url,
            'price_original': 'N/A',
            'rating_stars': 'N/A',
            'reviews_count': 'N/A',
            'asin_signature': 'N/A',
        }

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
      if (imageUrl === 'N/A' && window.getComputedStyle && document.querySelector('#imgTagWrapperId')) {
        const bgImage = window.getComputedStyle(document.querySelector('#imgTagWrapperId')).getPropertyValue('background-image');
        if (bgImage && bgImage !== "none") {
            const urlMatch = bgImage.match(/url\("?(.+?)"?\)/);
            if (urlMatch && urlMatch[1]) imageUrl = urlMatch[1];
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
        'title': data.get('title', 'N/A'),
        'image_url': data.get('imageUrl', 'N/A'),
        'affiliate_url': affiliate_url_final,
        'price_original': data.get('price', 'N/A'),
        'rating_stars': rating_stars if rating_stars and rating_stars.replace('.', '', 1).isdigit() else 'N/A',
        'reviews_count': reviews_count if reviews_count and reviews_count.isdigit() else 'N/A',
        'asin_signature': asins_signature,
    }

def main():
    parser = argparse.ArgumentParser(description='Clean up a scraped Amazon promos CSV file by re-scraping incomplete rows.')
    parser.add_argument('input_csv', help='Path to the input CSV file to be cleaned.')
    args = parser.parse_args()

    load_dotenv()
    associate_tag = os.getenv('ASSOCIATE_TAG', 'shih-chiehhsu-20') 

    script_dir = os.path.dirname(os.path.abspath(__file__))
    input_csv_path = args.input_csv 

    # Define and create the output directory
    output_dir = os.path.join(script_dir, 'CSV_OUTPUT')
    os.makedirs(output_dir, exist_ok=True)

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

    print("[START] Processing CSV for incomplete rows...")
    cleaned_rows = []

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

        for i, row in enumerate(rows):
            print(f"\nProcessing row {i+1}/{len(rows)}: {row.get('promo_url', 'N/A')}")
            is_incomplete = False
            for col in COLUMNS_TO_CHECK:
                if row.get(col, '').strip() == 'N/A':
                    is_incomplete = True
                    break
            
            current_promo_url = row.get('promo_url', '')
            if not current_promo_url or not current_promo_url.startswith('http'):
                print(f"[SKIP] Invalid or missing promo_url for row {i+1}. Copying as is.")
                cleaned_rows.append(row)
                continue

            if is_incomplete:
                print(f"[INCOMPLETE] Row {i+1} requires re-scraping for URL: {current_promo_url}")
                try:
                    scraped_data = scrape_page(page, current_promo_url, associate_tag)
                    
                    all_na_scraped = all(scraped_data.get(key) == 'N/A' for key in ['title', 'image_url', 'price_original', 'rating_stars', 'reviews_count'])

                    if all_na_scraped:
                        landed_url = page.url
                        print(f"[DEBUG] All-N/A scrape result for {current_promo_url}. Landed URL: {landed_url}")
                        debug_dir = os.path.join(script_dir, 'debug')
                        os.makedirs(debug_dir, exist_ok=True)
                        
                        url_for_filename = current_promo_url.split('/')[-1].split('?')[0]
                        safe_filename = "".join([c if c.isalnum() else "_" for c in url_for_filename])
                        debug_html_path = os.path.join(debug_dir, f"{safe_filename}.html")
                        
                        with open(debug_html_path, 'w', encoding='utf-8') as f_debug:
                            f_debug.write(page.content())
                        print(f"[DEBUG] Saved HTML content to {debug_html_path}")

                    updated_row = row.copy()
                    updated_row.update(scraped_data)
                    cleaned_rows.append(updated_row)
                    print(f"[DONE] Re-scraped and updated row for {current_promo_url}")

                except Exception as e:
                    print(f"[ERROR] During re-scrape of {current_promo_url}: {e}")
                    failed_row = row.copy()
                    for col_key in COLUMNS_TO_CHECK: 
                        if col_key not in failed_row or not failed_row[col_key]:
                             failed_row[col_key] = 'N/A'
                    if 'affiliate_url' not in failed_row or not failed_row['affiliate_url']:
                        failed_row['affiliate_url'] = f"{current_promo_url}?tag={associate_tag}" if associate_tag else current_promo_url
                    cleaned_rows.append(failed_row)
            else:
                print(f"[COMPLETE] Row {i+1} is complete. Copying as is.")
                cleaned_rows.append(row)
        
        browser.close()

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    output_csv_filename = f'scraped_promos_page_cleaned_{timestamp}.csv'
    # Save the output file in the 'CSV_OUTPUT' subdirectory
    output_csv_path = os.path.join(output_dir, output_csv_filename)


    print(f"\n[COMPLETE] Writing {len(cleaned_rows)} rows to {output_csv_path}")
    if cleaned_rows:
        all_fieldnames = list(fieldnames) 
        if cleaned_rows: # Ensure fieldnames are consistent with actual data
            for key in cleaned_rows[0].keys():
                 if key not in all_fieldnames:
                    all_fieldnames.append(key)

        with open(output_csv_path, 'w', newline='', encoding='utf-8') as outfile:
            writer = csv.DictWriter(outfile, fieldnames=all_fieldnames, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(cleaned_rows)
        print(f"Successfully created {output_csv_path}")
    else:
        print("No data to write to the output file.")

if __name__ == '__main__':
    main()