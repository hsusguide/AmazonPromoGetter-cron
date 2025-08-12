#!/usr/bin/env python3
"""
deduplicate_csv_v2.py

This script reads a CSV file, cleans it, removes duplicates based on specific
criteria, and saves the result to a specified output CSV file. It is designed
to be run as a command-line tool.

The deduplication logic is as follows:
1. Rows with missing 'asin_signature' or 'discount_percent' are dropped.
2. For rows with the same 'asin_signature', the one with the highest
   'discount_percent' is kept.
3. If there's still a tie (same 'asin_signature' and 'discount_percent'),
   the first row encountered in the original file is kept.

Example Usage:
python3 deduplicate_csv_v2.py \
    --input-file /path/to/your/input.csv \
    --output-file /path/to/your/deduplicated_output.csv
"""
import pandas as pd
import argparse
import pathlib

def clean_and_deduplicate_csv(input_file_path, output_file_path):
    """
    Reads, cleans, and deduplicates a CSV file.

    Args:
        input_file_path (pathlib.Path): The path to the input CSV file.
        output_file_path (pathlib.Path): The path where the output CSV will be saved.
    """
    try:
        # --- 1. Read the CSV file ---
        # We read the file and keep the original index to preserve the original order for tie-breaking.
        df = pd.read_csv(input_file_path).reset_index()
        print(f"Successfully read {len(df)} rows from '{input_file_path.name}'.")

        # --- 2. Data Cleaning ---
        # Ensure required columns exist
        required_columns = ['asin_signature', 'discount_percent']
        if not all(col in df.columns for col in required_columns):
            print(f"Error: The CSV must contain the columns: {', '.join(required_columns)}")
            return

        # Drop rows where 'asin_signature' is 'N/A' or missing (NaN)
        initial_rows = len(df)
        df.dropna(subset=['asin_signature'], inplace=True)
        df = df[df['asin_signature'].astype(str).str.upper() != 'N/A']
        rows_after_asin_clean = len(df)
        print(f"Removed {initial_rows - rows_after_asin_clean} rows with missing or 'N/A' asin_signature.")
        
        # Drop rows where 'discount_percent' is missing
        initial_rows = len(df)
        df.dropna(subset=['discount_percent'], inplace=True)
        rows_after_discount_clean = len(df)
        print(f"Removed {initial_rows - rows_after_discount_clean} rows with missing discount_percent.")

        # Convert 'discount_percent' to a numeric type for sorting, coercing errors to NaN
        df['discount_percent'] = pd.to_numeric(df['discount_percent'], errors='coerce')
        df.dropna(subset=['discount_percent'], inplace=True) # Drop rows that couldn't be converted

        # --- 3. Deduplication Logic ---
        # Sort the DataFrame. Primary sort by 'asin_signature'.
        # Secondary sort by 'discount_percent' descending (max discount first).
        # Tertiary sort by original index to handle ties by keeping the first one that appeared.
        df_sorted = df.sort_values(by=['asin_signature', 'discount_percent', 'index'], ascending=[True, False, True])
        
        # Drop duplicates based on 'asin_signature', keeping the 'first' entry.
        initial_rows = len(df_sorted)
        df_deduplicated = df_sorted.drop_duplicates(subset='asin_signature', keep='first')
        rows_after_dedup = len(df_deduplicated)
        print(f"Removed {initial_rows - rows_after_dedup} duplicate rows.")

        # --- 4. Finalize and Save Output ---
        # Drop the temporary 'index' column
        df_final = df_deduplicated.drop(columns=['index'])

        # Save the cleaned DataFrame to the new CSV file using the specified output path
        df_final.to_csv(output_file_path, index=False)
        print(f"\nProcessing complete. Kept {len(df_final)} unique rows.")
        print(f"Output file saved as: {output_file_path}")
        
    except FileNotFoundError:
        print(f"Error: The file '{input_file_path}' was not found.")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")

def main():
    """
    Sets up command-line argument parsing and calls the main processing function.
    """
    parser = argparse.ArgumentParser(
        description="Clean and deduplicate a CSV file based on ASIN signature and highest discount.",
        formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--input-file",
        type=pathlib.Path,
        required=True,
        help="Full path to the input CSV file."
    )
    parser.add_argument(
        "--output-file",
        type=pathlib.Path,
        required=True,
        help="Full path where the deduplicated output CSV file will be saved."
    )
    args = parser.parse_args()
    
    clean_and_deduplicate_csv(args.input_file, args.output_file)

if __name__ == "__main__":
    main()
