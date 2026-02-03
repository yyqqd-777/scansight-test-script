import argparse
from datetime import datetime, timedelta
from collections import Counter
import os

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
serial_number = ''
version = ''
config_params = ''

# Set up argument parser
parser = argparse.ArgumentParser(
    description='Process ALLCAN-DM log file to compute statistics and output results to a uniquely named log file.'
)
parser.add_argument('log_file', type=str, help='Path to the ALLCAN-DM log file')
args = parser.parse_args()

log_file_path = args.log_file

with open(log_file_path, 'r') as f:
    for line in f:
        line = line.strip()
        # Skip empty lines
        if not line:
            continue

        # Split the line into parts
        parts = line.split(' - ', 2)
        if len(parts) < 3:
            print(f"Line format error: {line}")
            continue

        # Extract timestamp
        timestamp_str = parts[0]
        # Adjust the timezone offset to include a colon if necessary
        if len(timestamp_str) > 5 and (timestamp_str[-5] == '+' or timestamp_str[-5] == '-'):
            # Check if there's a colon in the timezone offset
            if ':' not in timestamp_str[-6:]:
                # Insert colon in timezone offset
                timestamp_str = timestamp_str[:-2] + ':' + timestamp_str[-2:]

        try:
            # Parse timestamp
            timestamp = datetime.strptime(timestamp_str, '%Y-%m-%dT%H:%M:%S.%f%z')
        except ValueError:
            print(f"Timestamp format error in line: {line}")
            continue

        timestamps.append(timestamp)

        log_level = parts[1]
        message = parts[2]

        if 'ALLCAN  DM at node' in message:
            # Extract ALLCAN information
            try:
                # Split message into words
                words = message.split()
                node_index = words.index('node') + 1
                version_index = words.index('version:') + 1
                sn_index = words.index('S/N:') + 1
                node = words[node_index]
                version_hex = words[version_index]
                version = words[version_index + 1].strip('()')
                serial_number = words[sn_index]
                allcan_info = f"Node: {node}, Version: {version_hex} ({version}), S/N: {serial_number}"
            except (ValueError, IndexError):
                print(f"Error parsing ALLCAN information in line: {line}")
                continue

        elif 'ALLCAN-DM config' in message:
            # Extract ALLCAN-DM configuration
            try:
                # Remove 'ALLCAN-DM config: ' prefix
                config_str = message.split('ALLCAN-DM config: ')[1]
                # Split configurations by ' / '
                configs = config_str.split(' / ')
                config_dict = {}
                for config in configs:
                    key, value = config.split(': ')
                    config_dict[key.strip()] = value.strip()
                # Build the configuration string
                allcan_dm_config = (
                    f"Exposure: {config_dict.get('exposure')}, LED: {config_dict.get('LED')}, "
                    f"Threshold: {config_dict.get('threshold')}, DM Cells: {config_dict.get('dm cells')}, "
                    f"DM Size (mm): {config_dict.get('dm size mm')}, "
                    f"Nominal Distance (mm): {config_dict.get('nominal distance mm')}"
                )
                # Store configuration parameters for filename
                config_params = f"Exp{config_dict.get('exposure')}_LED{config_dict.get('LED')}_Th{config_dict.get('threshold')}"
            except (ValueError, IndexError):
                print(f"Error parsing ALLCAN-DM configuration in line: {line}")
                continue

        elif 'Status:' in message:
            total_lines += 1
            status_timestamps.append(timestamp)
            try:
                # Remove 'Status: ' prefix
                status_str = message.split('Status: ')[1]
                # Split the status message into components
                status_parts = status_str.split()
                status = int(status_parts[0])
                label = status_parts[2]
                # Extract px, py, px_mm, py_mm, angle
                data_str = ' '.join(status_parts[3:])
                data_items = data_str.split(',')
                data_dict = {}
                for item in data_items:
                    if ':' in item:
                        key, value = item.strip().split(':')
                        data_dict[key.strip()] = value.strip()
                    else:
                        key_value = item.strip().split()
                        if len(key_value) == 2:
                            key, value = key_value
                            data_dict[key.strip()] = value.strip()

                px = int(float(data_dict.get('px', '0')))
                py = int(float(data_dict.get('py', '0')))
                px_mm = round(float(data_dict.get('px_mm', '0')), 1)
                py_mm = round(float(data_dict.get('py_mm', '0')), 1)
                angle = round(float(data_dict.get('angle', '0')), 1)

                # Append values to lists
                px_list.append(px)
                py_list.append(py)
                px_mm_list.append(px_mm)
                py_mm_list.append(py_mm)
                angle_list.append(angle)

                if status != 0:
                    non_zero_status_lines += 1
            except (ValueError, IndexError):
                print(f"Error parsing Status line: {line}")
                continue

# Prepare the log filename
if timestamps:
    test_start = timestamps[0]
    start_time_str = test_start.strftime('%Y%m%d_%H%M%S')
else:
    start_time_str = 'unknown_start'

# Sanitize serial_number and version for filename
serial_number_sanitized = serial_number.replace('0x', '')
version_sanitized = version.replace('.', '_')

# Build the output filename
output_filename = f"ALLCAN_Log_{start_time_str}_SN{serial_number_sanitized}_V{version_sanitized}_{config_params}.txt"

# Ensure the filename is safe
output_filename = output_filename.replace(' ', '_').replace('/', '_').replace(':', '_')

# Open the output file
with open(output_filename, 'w') as output_file:
    # Write test start and end timestamps
    if timestamps:
        test_start = timestamps[0]
        test_end = timestamps[-1]
        total_duration = test_end - test_start
        total_duration_seconds = total_duration.total_seconds()
        total_duration_str = str(timedelta(seconds=total_duration_seconds))
        output_file.write(f"Test start timestamp: {test_start}\n")
        output_file.write(f"Test end timestamp: {test_end}\n")
        output_file.write(f"Total test duration: {total_duration_str}\n")
    else:
        output_file.write("No timestamps available to calculate test duration.\n")

    # Write ALLCAN information
    if allcan_info:
        output_file.write("\nALLCAN Information:\n")
        output_file.write(allcan_info + "\n")
    if allcan_dm_config:
        output_file.write("\nALLCAN-DM Configuration:\n")
        output_file.write(allcan_dm_config + "\n")

    # Write total number of lines with 'Status:'
    output_file.write(f"\nTotal lines with 'Status:': {total_lines}\n")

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

        # Function to write value counts and min, max, range, and percentages
        def write_value_counts(file, name, counts, values_list, unit='', precision=1, thresholds=None):
            file.write(f"\nValue counts for {name}:\n")
            for value in sorted(counts):
                file.write(f"Value {value}: {counts[value]}\n")
            min_value = min(values_list)
            max_value = max(values_list)
            # Find the most probable value (mode)
            most_probable_value = max(counts, key=counts.get)
            r1 = round(most_probable_value - min_value, precision)
            r2 = round(max_value - most_probable_value, precision)
            range_value = max(r1, r2)
            file.write(f"min: {min_value}{unit} max: {max_value}{unit} range: +/- {range_value}{unit}\n")
            # Calculate percentages of measurements beyond thresholds from the most probable value
            if thresholds:
                total_measurements = len(values_list)
                for threshold, threshold_unit in thresholds:
                    count_beyond_threshold = sum(
                        1 for v in values_list if abs(v - most_probable_value) > threshold
                    )
                    percentage_beyond = (count_beyond_threshold / total_measurements) * 100
                    file.write(
                        f"Percentage of measurements more than {threshold}{threshold_unit} away from most probable value: {percentage_beyond:.2f}%\n"
                    )

        # Write value counts and percentages for each variable
        write_value_counts(
            output_file,
            'px',
            px_counts,
            px_list,
            unit='',
            precision=0,
            thresholds=[(2, ' pixels')]
        )
        write_value_counts(
            output_file,
            'py',
            py_counts,
            py_list,
            unit='',
            precision=0,
            thresholds=[(2, ' pixels')]
        )
        write_value_counts(
            output_file,
            'px_mm',
            px_mm_counts,
            px_mm_list,
            unit=' mm',
            thresholds=[(1, ' mm')]
        )
        write_value_counts(
            output_file,
            'py_mm',
            py_mm_counts,
            py_mm_list,
            unit=' mm',
            thresholds=[(1, ' mm')]
        )
        write_value_counts(
            output_file,
            'angle',
            angle_counts,
            angle_list,
            unit=' degrees',
            thresholds=[(0.5, ' degrees'), (1.0, ' degrees')]
        )
    else:
        output_file.write("No data available to compute value counts.\n")

    # Write the number of non-zero status lines
    output_file.write(f"\nNumber of lines with non-zero status: {non_zero_status_lines}\n")

    # Calculate maximum time gap between 'Status:' lines
    if len(status_timestamps) > 1:
        # Sort timestamps in case they are out of order
        status_timestamps.sort()
        # Calculate time differences between consecutive timestamps
        time_gaps = [(t2 - t1).total_seconds() for t1, t2 in zip(status_timestamps[:-1], status_timestamps[1:])]
        max_time_gap = max(time_gaps)
        output_file.write(f"\nMaximum time gap between 'Status:' lines: {max_time_gap} seconds\n")
    else:
        output_file.write("\nNot enough data to compute time gaps.\n")

print(f"Processing complete. Results saved to '{output_filename}'")
