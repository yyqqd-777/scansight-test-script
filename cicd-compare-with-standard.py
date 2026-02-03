import argparse
import pandas as pd
import numpy as np
import sys

def parse_arguments():
    parser = argparse.ArgumentParser(description="Compare CSV files for camera system testing.")
    parser.add_argument("--ref_csv", required=True, help="Path to the reference CSV file")
    parser.add_argument("--test_csv", required=True, help="Path to the test CSV file")
    parser.add_argument("--ref_images_tgz", required=False, help="Path to the TGZ file containing reference images")
    parser.add_argument("--threshold_pos", type=float, required=True, help="Threshold for position differences")
    parser.add_argument("--threshold_angle", type=float, required=True, help="Threshold for angle differences")
    return parser.parse_args()

def load_data(ref_csv, test_csv):
    ref_data = pd.read_csv(ref_csv)
    test_data = pd.read_csv(test_csv)
    return ref_data, test_data

def compute_manhattan_distance(x1, y1, x2, y2):
    return abs(x1 - x2) + abs(y1 - y2)

def compare_data(ref_data, test_data, threshold_pos, threshold_angle):
    # Initialize lists
    valid_ref_not_test = []
    valid_test_not_ref = []
    existing_ref_not_test = []
    manhattan_exceeds = []
    data_differs = []
    angle_differs = []

    ref_ids = set(ref_data['filename'])
    test_ids = set(test_data['filename'])

    existing_ref_not_test = list(ref_ids - test_ids)

    for _, row in ref_data.iterrows():
        if row['filename'] in test_ids:
            test_row = test_data[test_data['filename'] == row['filename']].iloc[0]
            if row['valid'] and not test_row['valid']:
                valid_ref_not_test.append(row['filename'])
            if not row['valid'] and test_row['valid']:
                valid_test_not_ref.append(row['filename'])
            if row['valid'] and test_row['valid']:
                if compute_manhattan_distance(row['posx'], row['posy'], test_row['posx'], test_row['posy']) > threshold_pos:
                    manhattan_exceeds.append(row['filename'])
                if row['decoded_string'] != test_row['decoded_string']:
                    data_differs.append(row['filename'])
                angle_diff = min(abs(row['angle'] - test_row['angle']), 360 - abs(row['angle'] - test_row['angle']))
                if angle_diff > threshold_angle:
                    angle_differs.append(row['filename'])

    return {
        'valid_ref_not_test': valid_ref_not_test,
        'valid_test_not_ref': valid_test_not_ref,
        'existing_ref_not_test': existing_ref_not_test,
        'manhattan_exceeds': manhattan_exceeds,
        'data_differs': data_differs,
        'angle_differs': angle_differs
    }

def main():
    args = parse_arguments()
    ref_data, test_data = load_data(args.ref_csv, args.test_csv)
    
    if args.ref_images_tgz:
        process_images_from_tgz(args.ref_images_tgz)

    results = compare_data(ref_data, test_data, args.threshold_pos, args.threshold_angle)
    
    error_conditions = (
        results['valid_ref_not_test'] or
        results['manhattan_exceeds'] or
        results['angle_differs'] or
        results['data_differs']
    )

    for key, value in results.items():
        print(f"{key}: {value}")

    if error_conditions:
        print("Errors detected, exiting with -1.")
        sys.exit(-1)

if __name__ == "__main__":
    main()

# 00:55:7b:b5:7d:f7