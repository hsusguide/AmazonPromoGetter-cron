#!/usr/bin/env python3
"""
merge_csv_dedupe.py

Scan a folder of CSV files, merge them into one output CSV,
and dedupe rows based on the 'asin_signature' column.
Also reports how many rows were duplicates.

Usage:
    python merge_csv_dedupe.py \
        --input-dir /path/to/csv_folder \
        --output-file /path/to/merged.csv
"""
import argparse
import csv
import sys
from pathlib import Path

def merge_and_dedupe(input_dir: Path, output_file: Path, key_column: str = 'asin_signature'):
    if not input_dir.is_dir():
        print(f"Error: input directory {input_dir} does not exist or is not a directory.", file=sys.stderr)
        sys.exit(1)

    csv_paths = sorted(input_dir.glob("*.csv"))
    if not csv_paths:
        print(f"No CSV files found in {input_dir}", file=sys.stderr)
        sys.exit(1)

    seen = set()
    total_duplicates = 0
    header = None

    with output_file.open('w', newline='', encoding='utf-8') as out_f:
        writer = None

        for path in csv_paths:
            with path.open(newline='', encoding='utf-8') as in_f:
                reader = csv.DictReader(in_f)
                if header is None:
                    header = reader.fieldnames
                    if key_column not in header:
                        print(f"Error: key column '{key_column}' not in {path.name}", file=sys.stderr)
                        sys.exit(1)
                    writer = csv.DictWriter(out_f, fieldnames=header)
                    writer.writeheader()

                for row in reader:
                    key = row.get(key_column, '').strip()
                    if key and key not in seen:
                        seen.add(key)
                        writer.writerow(row)
                    else:
                        total_duplicates += 1

    print(f"Merged {len(csv_paths)} files into {output_file}")
    print(f"Unique '{key_column}' values: {len(seen)}")
    print(f"Duplicate rows skipped: {total_duplicates}")


def parse_args():
    p = argparse.ArgumentParser(description="Merge CSVs and dedupe on a key column.")
    p.add_argument('--input-dir', '-i', type=Path, required=True,
                   help="Directory containing CSV files to merge")
    p.add_argument('--output-file', '-o', type=Path, required=True,
                   help="Path for the merged output CSV")
    p.add_argument('--key-column', '-k', default='asin_signature',
                   help="Column name to use for deduplication (default: asin_signature)")
    return p.parse_args()

if __name__ == '__main__':
    args = parse_args()
    merge_and_dedupe(args.input_dir, args.output_file, args.key_column)
