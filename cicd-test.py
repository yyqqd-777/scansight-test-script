import subprocess
import argparse
import re
import sys
import os
import shutil
import tarfile
import pandas as pd
import tarfile
import os
import sys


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

    ref_ids = set(ref_data["filename"])
    test_ids = set(test_data["filename"])

    existing_ref_not_test = list(ref_ids - test_ids)

    for _, row in ref_data.iterrows():
        if row["filename"] in test_ids:
            test_row = test_data[test_data["filename"] == row["filename"]].iloc[0]
            if row["valid"] and not test_row["valid"]:
                valid_ref_not_test.append(row["filename"])
            if not row["valid"] and test_row["valid"]:
                valid_test_not_ref.append(row["filename"])
            if row["valid"] and test_row["valid"]:
                if (
                    compute_manhattan_distance(
                        row["posx"], row["posy"], test_row["posx"], test_row["posy"]
                    )
                    > threshold_pos
                ):
                    manhattan_exceeds.append(row["filename"])
                if row["decoded_string"] != test_row["decoded_string"]:
                    data_differs.append(row["filename"])
                angle_diff = min(
                    abs(row["angle"] - test_row["angle"]),
                    360 - abs(row["angle"] - test_row["angle"]),
                )
                if angle_diff > threshold_angle:
                    angle_differs.append(row["filename"])

    return {
        "valid_ref_not_test": valid_ref_not_test,
        "valid_test_not_ref": valid_test_not_ref,
        "existing_ref_not_test": existing_ref_not_test,
        "manhattan_exceeds": manhattan_exceeds,
        "data_differs": data_differs,
        "angle_differs": angle_differs,
    }


def setup_directory(path):
    if os.path.exists(path):
        shutil.rmtree(path)
        print(f"Removed existing directory: {path}")
    os.makedirs(path)
    print(f"Created new directory: {path}")


def copy_files_and_unpack_tgz(source_folder, target_folder):
    # Copy all files from source to target
    for item in os.listdir(source_folder):
        source_path = os.path.join(source_folder, item)
        target_path = os.path.join(target_folder, item)

        if os.path.isfile(source_path):
            shutil.copy2(source_path, target_path)
            print(f"Copied {source_path} to {target_path}")

    # Search and unpack .tgz file
    for item in os.listdir(source_folder):
        if item.endswith(".tgz"):
            tgz_path = os.path.join(source_folder, item)
            try:
                with tarfile.open(tgz_path, "r:gz") as tar:
                    tar.extractall(path=target_folder)
                    print(f"Unpacked {tgz_path} in {target_folder}")
            except Exception as e:
                print(f"Failed to unpack {tgz_path}: {str(e)}")
            break


def run_command(command):
    """Runs a shell command and handles output."""
    try:
        print(f"Executing: {' '.join(command)}")
        result = subprocess.run(
            command,
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        print(f"result.stdout={result.stdout}")
        return result
    except subprocess.CalledProcessError as e:
        print(f"Error executing {' '.join(command)}: {e.stderr}")
        raise


def parse_timing_output(output):
    print(f"Timing output:\n{output}")
    # Regex patterns to extract timing data
    max_time_pattern = r"Maximum: (\d+\.\d+) ms"
    mean_time_pattern = r"Mean time: (\d+\.\d+) ms"
    stddev_pattern = r"StdDev: (\d+\.\d+) ms"

    max_time = float(re.search(max_time_pattern, output).group(1))
    mean_time = float(re.search(mean_time_pattern, output).group(1))
    stddev = float(re.search(stddev_pattern, output).group(1))

    return max_time, mean_time, stddev


def check_timing_conditions(
    max_time, mean_time, stddev, max_time_below, mean_time_below, stddev_below
):
    results = {
        "max_time_ok": max_time < max_time_below,
        "mean_time_ok": mean_time < mean_time_below,
        "stddev_ok": stddev < stddev_below,
    }
    return results


def main():
    # Set up the environment without the DISPLAY variable
    env = os.environ.copy()
    env.pop("DISPLAY", None)  # Remove DISPLAY variable if exists

    parser = argparse.ArgumentParser(
        description="Run and check timing command for the camera system."
    )
    parser.add_argument(
        "--threshold", type=int, required=True, help="Threshold for decoding"
    )
    parser.add_argument(
        "--num-frames",
        type=int,
        required=True,
        help="Number of frames to capture and analyze",
    )
    parser.add_argument(
        "--maximum-time-below",
        type=float,
        required=True,
        help="Maximum allowed time in milliseconds",
    )
    parser.add_argument(
        "--mean-time-below",
        type=float,
        required=True,
        help="Mean allowed time in milliseconds",
    )
    parser.add_argument(
        "--stddev-below",
        type=float,
        required=True,
        help="Standard deviation allowed limit in milliseconds",
    )
    args = parser.parse_args()

    print("Start timing test")
    # Fill in the cache, etc
    command = [
        "python3",
        "./tests/test-client.py",
        "timing",
        "--threshold",
        str(args.threshold),
        "--num-frames",
        "100",
    ]
    # Run the command and capture the output
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        env=env,
    )
    stdout, stderr = process.communicate()
    if process.returncode != 0:
        print("Error running the timing (warming up) command:", stderr)
        sys.exit(-1)

    # That is the good one
    command = [
        "python3",
        "./tests/test-client.py",
        "timing",
        "--threshold",
        str(args.threshold),
        "--num-frames",
        str(args.num_frames),
    ]
    # Run the command and capture the output
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        env=env,
    )
    stdout, stderr = process.communicate()

    if process.returncode != 0:
        print("Error running the timing (measurement) command:", stderr)
        sys.exit(-1)

    # Parse the output from the command
    max_time, mean_time, stddev = parse_timing_output(stdout)

    # Check the conditions
    results = check_timing_conditions(
        max_time,
        mean_time,
        stddev,
        args.maximum_time_below,
        args.mean_time_below,
        args.stddev_below,
    )

    # Print the results and exit accordingly
    print("Maximum Time OK:", results["max_time_ok"])
    print("Mean Time OK:", results["mean_time_ok"])
    print("Standard Deviation OK:", results["stddev_ok"])

    if not (
        results["max_time_ok"] and results["mean_time_ok"] and results["stddev_ok"]
    ):
        sys.exit(-1)

    print("Timing test ok")

    print("Decoding test")

    # Setup directory paths
    target_directory = "./tmp/cicd-reference/"
    source_directory = "./tests/test-set-1/"

    # Setup target directory
    setup_directory(target_directory)

    # Copy files and unpack tgz
    copy_files_and_unpack_tgz(source_directory, target_directory)

    # This is the process we are interested in
    # python3 ./tests/test-client.py decode-dataset --threshold 2300 --debug-decode false  --folder ./tests/test-set-1/

    command = [
        "python3",
        "./tests/test-client.py",
        "decode-dataset",
        "--threshold",
        str(args.threshold),
        "--folder",
        target_directory,
    ]

    # Run the command and capture the output
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        env=env,
    )

    stdout, stderr = process.communicate()

    ref_csv = "./tests/test-set-1/decode.csv"
    test_csv = "./tmp/decode.csv"
    ref_data, test_data = load_data(ref_csv, test_csv)

    threshold_pos = 4
    threshold_angle = 1

    results = compare_data(ref_data, test_data, threshold_pos, threshold_angle)

    error_conditions = (
        len(results["valid_ref_not_test"]) > 2
        or results["manhattan_exceeds"]
        or results["angle_differs"]
        or results["data_differs"]
    )

    for key, value in results.items():
        print(f"{key}: {value}")

    if error_conditions:
        print("Errors detected, exiting with -1.")
        sys.exit(-1)
    else:
        print("Decoding test OK.")


if __name__ == "__main__":
    main()
