import os
import sys
import pandas as pd

def main(folder_path, save_results=True):
    output_filename = "rows_with_null_discounted_but_not_null_original.csv"
    results = []
    required_cols = {'price_discounted', 'price_original'}

    for filename in os.listdir(folder_path):
        if filename.endswith(".csv"):
            filepath = os.path.join(folder_path, filename)
            try:
                df = pd.read_csv(filepath)

                # Normalize column names (strip and lower)
                df.columns = df.columns.str.strip().str.lower()

                # Check if required columns are present
                missing_cols = required_cols - set(df.columns)
                if missing_cols:
                    print(f"{filename}: Missing required columns: {missing_cols}")
                    continue

                # Filter for rows with NULL price_discounted but NOT NULL price_original
                bad_rows = df[df['price_discounted'].isnull() & df['price_original'].notnull()]
                if not bad_rows.empty:
                    bad_rows['source_file'] = filename
                    results.append(bad_rows)
                    print(f"{filename}: Found {len(bad_rows)} problematic rows.")
                else:
                    print(f"{filename}: No issues found.")
            except Exception as e:
                print(f"Error reading {filename}: {e}")

    # Combine and optionally export results
    if results:
        combined_df = pd.concat(results, ignore_index=True)
        if save_results:
            output_path = os.path.join(folder_path, output_filename)
            combined_df.to_csv(output_path, index=False)
            print(f"\nSaved results to {output_path}")
    else:
        print("\nNo rows with NULL price_discounted and NOT NULL price_original were found.")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python check_price_discounted_null.py <folder_path>")
    else:
        folder_path = sys.argv[1]
        main(folder_path)
