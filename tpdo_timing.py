import canopen
import time
import argparse
import struct
import requests
import os
import sys
import threading
import socket
import json
from loguru import logger
import subprocess
import os
import re


sys.path.append("..")
from cia402 import FlowServo

# Servo configuration
servo_config = {
    "nodeid": 0x7E,
    "control mode": "PROFILED POSITION",
    "acceleration": 11000,
    "deceleration": 11000,
    "max velocity": 3500,
    "coefficient": 133.3333,
    "direction": 1,
    "home speed": 300,
    "home offset": 0,
    "home torque": 1000,
}

# Synchronization time
SYNC_TIME = 0.01


def check_rail_position(value):
    """Validate rail position argument."""
    ivalue = int(value)
    if ivalue < 0 or ivalue > 2000:
        raise argparse.ArgumentTypeError(
            f"rail_position must be between 0 and 2000. Received {value}."
        )
    return ivalue


def decode_datamatrix(filename):
    """
    Decodes a DataMatrix barcode from an image file using ZXingReader.

    Args:
        filename (str): The path to the image file.

    Returns:
        dict or None: A dictionary containing the DataMatrix information if found, or None otherwise.
    """
    try:
        # Run the ZXingReader command
        result = subprocess.run(
            ["ZXingReader", filename],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=True,
        )
        output = result.stdout.strip()

        # Check if no barcode was found
        if "No barcode found" in output:
            return None

        # Parse the output into a dictionary
        data = {}
        for line in output.splitlines():
            # Ignore empty lines
            if not line.strip():
                continue
            # Split the line into key and value
            if ":" in line:
                key, value = line.split(":", 1)
                data[key.strip()] = value.strip()
            else:
                continue

        return data

    except subprocess.CalledProcessError as e:
        # Handle errors (e.g., file not found, command not found)
        print(f"Error decoding DataMatrix: {e}")
        return None


def is_fault(frame_servo) -> bool:
    return frame_servo.is_fault()


def frame_reset(frame_servo) -> bool:
    logger.info("Frame reset thread start.")
    frame_servo.home_reset_of_negative_sensor_limit()
    logger.info("Frame reset thread finish.")
    frame_servo.enable()
    return not is_fault(frame_servo)


def frame_move(frame_servo, position_mm) -> bool:
    logger.info("Frame move thread start.")
    if position_mm < 0:
        position_mm = 0
    if position_mm > 2000:
        position_mm = 2000
    frame_servo.save_pp_mode_target_position(position_mm)
    frame_servo.pp_mode_move()
    logger.info("Frame move thread finish.")
    return True


def capture_candump_output(dt):
    try:
        log_file_path = "./tmp/candump.log"

        process = subprocess.Popen(
            f"rm -fr {log_file_path} && candump -ta can0 > {log_file_path}",
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        start_time = time.time()

        while time.time() - start_time < dt:
            time.sleep(0.1)  # Small sleep to prevent busy-waiting

        process.terminate()
        process.wait()  # Ensure the process has terminated

        output_lines = []
        with open(log_file_path, "r") as log_file:
            output_lines = log_file.readlines()

        return [line.strip() for line in output_lines]

    except Exception as e:
        print(f"An error occurred: {e}")
        return []


def count_frames_by_id(can_lines, target_frame_id):
    count = 0

    for line in can_lines:
        line = line.strip()
        if not line:
            continue

        parts = line.split()
        if len(parts) < 3:
            continue

        # Extract the frame ID
        frame_id_part = parts[2]  # e.g., '080'

        # Remove any trailing colons from frame ID
        frame_id = frame_id_part.strip(":")

        # Compare with target frame ID
        if frame_id == target_frame_id:
            count += 1

    return count


def find_frame_occurrences_between_080(candump_output, target_frame_id):

    count_target = 0
    occurrences_no_target = []
    occurrences_multiple_target = []
    time_080_prev = None  # Time of the previous '080' frame

    for line in candump_output:
        line = line.strip()
        if not line:
            continue

        parts = line.split()
        if len(parts) < 3:
            continue  # Skip malformed lines

        # Extract the timestamp and frame ID
        timestamp_part = parts[0]  # e.g., '(1728522762.256750)'
        frame_id_part = parts[2]  # e.g., '184'

        # Remove parentheses from the timestamp and convert to float
        timestamp_str = timestamp_part.strip("()")
        try:
            timestamp = float(timestamp_str)
        except ValueError:
            continue  # Skip line if timestamp is not a valid float

        # Remove any trailing colons from frame ID
        frame_id = frame_id_part.strip(":")

        if frame_id == "080":
            if time_080_prev is None:
                # This is the first '080' frame encountered
                time_080_prev = timestamp
                count_target = 0  # Reset the count of target frames
            else:
                # Found the next '080' frame
                time_080_start = time_080_prev
                time_080_end = timestamp

                if count_target == 0:
                    # No target frames between '080's
                    occurrences_no_target.append((time_080_start, time_080_end))
                elif count_target > 1:
                    # More than one target frame between '080's
                    occurrences_multiple_target.append(
                        (time_080_start, time_080_end, count_target)
                    )

                # Reset for the next interval
                count_target = 0
                time_080_prev = timestamp  # Update the previous '080' timestamp
        elif frame_id == target_frame_id:
            if time_080_prev is not None:
                # We are between '080's; count the target frames
                count_target += 1
        else:
            # Other frame IDs are ignored
            pass

    # Output the occurrences
    print(
        f"Occurrences with no '{target_frame_id}' frames between '080's: {len(occurrences_no_target)}"
    )
    print(
        f"Occurrences with more than one '{target_frame_id}' frames between '080's: {len(occurrences_multiple_target)} "
    )


def main():
    logger.remove()
    logger.add(sys.stderr, level="WARNING")
    global cnt
    global measurements

    parser = argparse.ArgumentParser(description="DataMatrix decoding script.")
    parser.add_argument("--node_id", type=int, required=True, help="Node ID")
    parser.add_argument("--eds-filename", type=str, required=True, help="ALLCAN-DM EDS")
    parser.add_argument(
        "--rail_position",
        type=check_rail_position,
        default=1050,
        help="Rail position in mm (0-2000, default: 1050)",
    )
    parser.add_argument(
        "--has-rail",
        type=int,
        default=1,
        required=False,
        help="has rail? 1: Yes, 0: No",
    )
    args = parser.parse_args()

    node_id = args.node_id
    eds_filename = args.eds_filename
    rail_position = args.rail_position
    has_rail = args.has_rail

    logger.info("Start")
    network = canopen.Network()
    network.connect(channel="can0", bustype="socketcan")
    node = network.add_node(node_id, eds_filename)

    if has_rail:
        frame_servo = FlowServo(
            network, SYNC_TIME, servo_config, eds="./cia402/flowservo.eds"
        )
        network.sync.start(0.01)
        frame_servo.canopen_init()
        frame_servo.canopen_node.sdo["digital input control"][
            "special function enable"
        ].raw = 0x07
        # network.sync.start(SYNC_TIME)
        frame_servo.init_402()
        frame_reset(frame_servo)
        frame_move(frame_servo, 0)
        frame_move(frame_servo, rail_position)
        time.sleep(0.5)
    else:
        network.sync.start(SYNC_TIME)

    print("Set the parameters")
    node.nmt.state = "PRE-OPERATIONAL"
    node.sdo["Sensor configuration"]["Datamatrix type"].raw = 16
    node.sdo["Sensor configuration"]["Datamatrix size mmx10"].raw = 23
    node.sdo["Sensor configuration"]["Convolution threshold"].raw = 2350
    node.sdo["Sensor configuration"]["Exposure"].raw = 300
    node.sdo["Sensor configuration"]["Nominal distance mm"].raw = 100
    node.sdo["Sensor configuration"]["LED power control"].raw = 24

    print("Wait for camera to restart")
    time.sleep(10)

    print("Set the TPDOs")
    node.tpdo.read()
    node.tpdo[1].clear()
    node.tpdo[2].clear()
    node.tpdo[3].clear()
    node.tpdo[4].clear()

    node.tpdo[1].add_variable("Sensor output", "Posx px")  # 2 bytes
    node.tpdo[1].add_variable("Sensor output", "Posy px")  # 2 bytes
    node.tpdo[1].add_variable("Sensor output", "Angle fine")  # 2 bytes
    node.tpdo[1].add_variable("Sensor output", "Status")  # 1 bytes

    node.tpdo[1].trans_type = 1
    node.tpdo[1].enabled = True

    # node.tpdo[2].add_variable("Sensor output","Posx mm") # 2 bytes
    # node.tpdo[2].add_variable("Sensor output","Posy mm") # 2 bytes
    # node.tpdo[2].add_variable("Sensor output","Distance mm") # 2 bytes
    # node.tpdo[2].trans_type = 1
    # node.tpdo[2].enabled = True

    # node.tpdo[3].add_variable("Sensor output","Encoded string short")
    # node.tpdo[3].trans_type = 1
    # node.tpdo[3].enabled = True

    # Save new configuration (node must be in pre-operational)
    node.tpdo.save()
    time.sleep(0.1)

    cnt = 0
    measurements = []

    collection_time_s = 30
    print(f"Collect {collection_time_s} s of data")
    node.nmt.state = "OPERATIONAL"
    # Capture the output
    candump_output = capture_candump_output(collection_time_s)

    node.nmt.state = "PRE-OPERATIONAL"

    frames_of_interest = ["080", "184"]
    tpdo_frames = ["184"]
    for frame_type in tpdo_frames:
        find_frame_occurrences_between_080(candump_output, frame_type)

    for frame_type in frames_of_interest:
        print(
            f"total of sync  {frame_type} fames: {count_frames_by_id(candump_output, frame_type):}"
        )

    filename = "./tmp/candump.log"
    try:
        with open(filename, "w") as file:
            for line in candump_output:
                file.write(line + "\n")
        print(f"candump output has been saved to '{filename}'.")
    except Exception as e:
        print(f"An error occurred while saving to file: {e}")

    network.disconnect()
    logger.info("End")
    return


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
