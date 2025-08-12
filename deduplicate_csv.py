import pandas as pd
import os
from datetime import datetime

def clean_and_deduplicate_csv(input_file_path):
    """
    Reads a CSV file, cleans it, removes duplicates based on specific criteria,
    and saves the result to a new timestamped CSV file.

    The deduplication logic is as follows:
    1. Rows with missing 'asin_signature' or 'discount_percent' are dropped.
    2. For rows with the same 'asin_signature', the one with the highest
       'discount_percent' is kept.
    3. If there's still a tie (same 'asin_signature' and 'discount_percent'),
       the first row encountered in the original file is kept.

    Args:
        input_file_path (str): The full path to the input CSV file.

    Returns:
        str: The path to the newly created output file, or None if an error occurred.
    """
    # --- 1. Validate Input File ---
    if not os.path.exists(input_file_path):
        print(f"Error: The file '{input_file_path}' was not found.")
        return None
    
    if not input_file_path.lower().endswith('.csv'):
        print(f"Error: The file '{input_file_path}' does not appear to be a CSV file.")
        return None

    try:
        # --- 2. Read the CSV file ---
        # We read the file and keep the original index to preserve the original order for tie-breaking.
        df = pd.read_csv(input_file_path).reset_index()
        print(f"Successfully read {len(df)} rows from '{os.path.basename(input_file_path)}'.")

        # --- 3. Data Cleaning ---
        # Ensure required columns exist
        required_columns = ['asin_signature', 'discount_percent']
        if not all(col in df.columns for col in required_columns):
            print(f"Error: The CSV must contain the columns: {', '.join(required_columns)}")
            return None

        # Drop rows where 'asin_signature' is 'N/A' or missing (NaN)
        initial_rows = len(df)
        df.dropna(subset=['asin_signature'], inplace=True)
        df = df[df['asin_signature'].str.upper() != 'N/A']
        rows_after_asin_clean = len(df)
        print(f"Removed {initial_rows - rows_after_asin_clean} rows with missing or 'N/A' asin_signature.")
        
        # Drop rows where 'discount_percent' is missing
        initial_rows = len(df)
        df.dropna(subset=['discount_percent'], inplace=True)
        rows_after_discount_clean = len(df)
        print(f"Removed {initial_rows - rows_after_discount_clean} rows with missing discount_percent.")

        # Convert 'discount_percent' to a numeric type for sorting, coercing errors to NaN
        df['discount_percent'] = pd.to_numeric(df['discount_percent'], errors='coerce')
        # Drop any rows that couldn't be converted
        df.dropna(subset=['discount_percent'], inplace=True)

        # --- 4. Deduplication Logic ---
        # Sort the DataFrame. The primary sort is by 'asin_signature'.
        # The secondary sort is by 'discount_percent' in descending order to bring the max discount to the top of each group.
        # The tertiary sort is by the original index ('index') to handle ties by keeping the first one that appeared.
        df_sorted = df.sort_values(by=['asin_signature', 'discount_percent', 'index'], ascending=[True, False, True])
        
        # Drop duplicates based on 'asin_signature', keeping the 'first' entry.
        # Because of the sorting, 'first' is now the one with the highest discount, or the original first if discounts were tied.
        initial_rows = len(df_sorted)
        df_deduplicated = df_sorted.drop_duplicates(subset='asin_signature', keep='first')
        rows_after_dedup = len(df_deduplicated)
        print(f"Removed {initial_rows - rows_after_dedup} duplicate rows.")

        # --- 5. Finalize and Save Output ---
        # Drop the temporary 'index' column we created
        df_final = df_deduplicated.drop(columns=['index'])

        # Generate the output filename
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_filename = f"deduplicated_{timestamp}.csv"
        
        # Get the directory of the input file to save the output in the same place
        output_directory = os.path.dirname(input_file_path)
        output_file_path = os.path.join(output_directory, output_filename)

        # Save the cleaned DataFrame to the new CSV file
        df_final.to_csv(output_file_path, index=False)
        print(f"\nProcessing complete. Kept {len(df_final)} unique rows.")
        print(f"Output file saved as: {output_file_path}")
        
        return output_file_path

    except Exception as e:
        print(f"An unexpected error occurred: {e}")
        return None

if __name__ == "__main__":
    # This allows the script to be run from the command line.
    # It will prompt the user for the path to their input file.
    input_path = input("Please enter the full path to your input CSV file: ")
    clean_and_deduplicate_csv(input_path)
