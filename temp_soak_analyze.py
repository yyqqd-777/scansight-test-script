import re
from datetime import datetime, timedelta
import argparse
from collections import Counter

# Initialize variables
total_lines = 0
non_zero_status_lines = 0
px_list = []
py_list = []
px_mm_list = []
py_mm_list = []
angle_list = []
timestamps = []
status_timestamps = []

# Variables to store ALLCAN information
allcan_info = ''
allcan_dm_config = ''

# Regex patterns to extract data
status_pattern = r'Status: (\d+) Label: (\S+) px: (\S+) , py: (\S+) , px_mm: (\S+) , py_mm: (\S+) , angle: (\S+)'
allcan_pattern = r'ALLCAN\s+DM at node (\d+) version: (\S+) \((\S+)\)\s+S/N: (\S+)'
config_pattern = r'ALLCAN-DM config: exposure: (\d+) / LED: (\d+) / threshold: (\d+) / dm cells: (\d+) / dm size mm: (\d+) / nominal distance mm: (\d+)'

# Set up argument parser
parser = argparse.ArgumentParser(description='Process log file to compute statistics.')
parser.add_argument('log_file', type=str, help='Path to the log file')
args = parser.parse_args()

log_file_path = args.log_file

with open(log_file_path, 'r') as f:
    for line in f:
        # Extract timestamp
        timestamp_str = line[:32]  # '2024-11-05T20:51:55.055329-0500'
        tz_str = timestamp_str[-5:]
        if tz_str[0] in ('+', '-') and len(tz_str) == 5:
            # Insert colon in timezone offset
            tz_formatted = tz_str[:3] + ':' + tz_str[3:]
            timestamp_str_colon = timestamp_str[:-5] + tz_formatted
            try:
                # Parse timestamp with adjusted timezone format
                timestamp = datetime.strptime(timestamp_str_colon, '%Y-%m-%dT%H:%M:%S.%f%z')
                timestamps.append(timestamp)
            except ValueError:
                print(f"Timestamp format error in line: {line}")
                continue
        else:
            print(f"Invalid timezone format in line: {line}")
            continue

        if 'ALLCAN  DM at node' in line:
            # Extract ALLCAN information
            allcan_match = re.search(allcan_pattern, line)
            if allcan_match:
                node = allcan_match.group(1)
                version_hex = allcan_match.group(2)
                version = allcan_match.group(3)
                serial_number = allcan_match.group(4)
                allcan_info = f"Node: {node}, Version: {version_hex} ({version}), S/N: {serial_number}"
        elif 'ALLCAN-DM config' in line:
            # Extract ALLCAN-DM configuration
            config_match = re.search(config_pattern, line)
            if config_match:
                exposure = config_match.group(1)
                led = config_match.group(2)
                threshold = config_match.group(3)
                dm_cells = config_match.group(4)
                dm_size_mm = config_match.group(5)
                nominal_distance_mm = config_match.group(6)
                allcan_dm_config = (
                    f"Exposure: {exposure}, LED: {led}, Threshold: {threshold}, "
                    f"DM Cells: {dm_cells}, DM Size (mm): {dm_size_mm}, Nominal Distance (mm): {nominal_distance_mm}"
                )
        elif 'Status:' in line:
            total_lines += 1
            status_timestamps.append(timestamp)
            # Extract data using regex
            match = re.search(status_pattern, line)
            if match:
                status = int(match.group(1))
                label = match.group(2)
                px = int(float(match.group(3)))
                py = int(float(match.group(4)))
                px_mm = round(float(match.group(5)), 1)
                py_mm = round(float(match.group(6)), 1)
                angle = round(float(match.group(7)), 1)
                # Append values to lists
                px_list.append(px)
                py_list.append(py)
                px_mm_list.append(px_mm)
                py_mm_list.append(py_mm)
                angle_list.append(angle)
                if status != 0:
                    non_zero_status_lines += 1
            else:
                print(f"Line did not match pattern: {line}")

# Calculate total test duration and print start and end timestamps
if timestamps:
    test_start = timestamps[0]
    test_end = timestamps[-1]
    total_duration = test_end - test_start
    total_duration_seconds = total_duration.total_seconds()
    total_duration_str = str(timedelta(seconds=total_duration_seconds))
    print(f"Test start timestamp: {test_start}")
    print(f"Test end timestamp: {test_end}")
    print(f"Total test duration: {total_duration_str}")
else:
    print("No timestamps available to calculate test duration.")

# Print ALLCAN information
if allcan_info:
    print("\nALLCAN Information:")
    print(allcan_info)
if allcan_dm_config:
    print("\nALLCAN-DM Configuration:")
    print(allcan_dm_config)

# Print total number of lines with 'Status:'
print(f"\nTotal lines with 'Status:': {total_lines}")

# Check if data lists are not empty before computing value counts
if px_list:
    # Compute value counts for px and py (integers)
    px_counts = Counter(px_list)
    py_counts = Counter(py_list)

    # Compute value counts for px_mm and py_mm (rounded to 0.1 mm)
    px_mm_counts = Counter(px_mm_list)
    py_mm_counts = Counter(py_mm_list)

    # Compute value counts for angle (rounded to 0.1 degrees)
    angle_counts = Counter(angle_list)

    # Function to print value counts and min, max, range, and percentages
    def print_value_counts(name, counts, values_list, unit='', precision=1, thresholds=None):
        print(f"\nValue counts for {name}:")
        for value in sorted(counts):
            print(f"Value {value}: {counts[value]}")
        min_value = min(values_list)
        max_value = max(values_list)
        # Find the most probable value (mode)
        most_probable_value = max(counts, key=counts.get)
        r1 = round(most_probable_value - min_value, precision)
        r2 = round(max_value - most_probable_value, precision)
        range_value = max(r1, r2)
        print(f"min: {min_value}{unit} max: {max_value}{unit} range: +/- {range_value}{unit}")
        # Calculate percentages of measurements beyond thresholds from the most probable value
        if thresholds:
            total_measurements = len(values_list)
            for threshold, threshold_unit in thresholds:
                count_beyond_threshold = sum(
                    1 for v in values_list if abs(v - most_probable_value) > threshold
                )
                percentage_beyond = (count_beyond_threshold / total_measurements) * 100
                print(
                    f"Percentage of measurements more than {threshold}{threshold_unit} away from most probable value: {percentage_beyond:.2f}%"
                )

    # Print value counts and percentages for each variable
    print_value_counts(
        'px',
        px_counts,
        px_list,
        unit='',
        precision=0,
        thresholds=[(2, ' pixels')]
    )
    print_value_counts(
        'py',
        py_counts,
        py_list,
        unit='',
        precision=0,
        thresholds=[(2, ' pixels')]
    )
    print_value_counts(
        'px_mm',
        px_mm_counts,
        px_mm_list,
        unit=' mm',
        thresholds=[(1, ' mm')]
    )
    print_value_counts(
        'py_mm',
        py_mm_counts,
        py_mm_list,
        unit=' mm',
        thresholds=[(1, ' mm')]
    )
    print_value_counts(
        'angle',
        angle_counts,
        angle_list,
        unit=' degrees',
        thresholds=[(0.5, ' degrees'), (1.0, ' degrees')]
    )
else:
    print("No data available to compute value counts.")

# Print the number of non-zero status lines
print(f"\nNumber of lines with non-zero status: {non_zero_status_lines}")

# Calculate maximum time gap between 'Status:' lines
if len(status_timestamps) > 1:
    # Sort timestamps in case they are out of order
    status_timestamps.sort()
    # Calculate time differences between consecutive timestamps
    time_gaps = [(t2 - t1).total_seconds() for t1, t2 in zip(status_timestamps[:-1], status_timestamps[1:])]
    max_time_gap = max(time_gaps)
    print(f"\nMaximum time gap between 'Status:' lines: {max_time_gap} seconds")
else:
    print("\nNot enough data to compute time gaps.")
