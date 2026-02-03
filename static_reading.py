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


def move_to(frame_servo, target_pos):
    """
    Moves the servo to the target position and records time and position during the movement.

    :param frame_servo: The servo object.
    :param target_pos: The target position to move the servo to.
    :return: A list of tuples containing time and position during the movement.
    """
    logger.info(f"Moving to position {target_pos} mm")
    movement_data = []

    def move_servo():
        frame_move(frame_servo, target_pos)

    initial_pos = frame_servo.get_actual_position()
    initial_vel = frame_servo.get_actual_velocity()
    start_time = time.time()

    movement_data.append((start_time - start_time, initial_pos, initial_vel))

    move_thread = threading.Thread(target=move_servo)
    move_thread.start()

    while move_thread.is_alive():
        current_pos = frame_servo.get_actual_position()
        current_vel = frame_servo.get_actual_velocity()
        current_time = time.time()
        movement_data.append((current_time - start_time, current_pos, current_vel))
        time.sleep(0.01)

    end_time = time.time()
    final_pos = frame_servo.get_actual_position()
    final_vel = frame_servo.get_actual_velocity()
    movement_data.append((end_time - start_time, final_pos, final_vel))

    return movement_data


def read_pgm_image(node, filename):
    """
    Reads the image from the device and saves it as a PGM file.

    Args:
        node: The CANopen node.
        filename (str): The path to save the PGM image.
    """
    # Request to save the image
    node.sdo[0x2114][1].raw = 1
    image_size_bytes = 0
    while image_size_bytes == 0:
        time.sleep(0.01)
        image_size_bytes = node.sdo[0x2114][2].raw

    image_w = node.sdo[0x2114][4].raw
    image_h = node.sdo[0x2114][5].raw

    num_pixels = image_w * image_h

    print(f"Image requested")
    print(f"Image size = {image_size_bytes} bytes")
    print(f"Image resolution = {image_w} W x {image_h} H")

    t0 = time.time()

    with node.sdo[0x2114][3].open("rb", block_transfer=True) as infile:
        image_data = infile.read()
    t1 = time.time()

    dt = t1 - t0
    print(f"Total time = {dt:.2f}s, Data rate = {image_size_bytes / dt:.2f} bytes/s")

    # Save the PGM file
    with open(filename, "wb") as pgm_file:
        # Write the PGM header
        pgm_file.write(b"P5\n")  # PGM format
        pgm_file.write(f"{image_w} {image_h}\n".encode())  # Width and height
        pgm_file.write(b"255\n")  # Maximum pixel value
        # Write the image data
        pgm_file.write(image_data)


cnt = 0
measurements = []


def tpdo_callback(message):
    global cnt
    global measurements

    # print(f'{message.name} received')
    # for var in message:
    #     print(f'{var.name} = {var.raw}')

    item = {}
    item["time"] = time.time()
    item["status"] = message["Sensor output.Status"].raw
    item["x_pos_px"] = message["Sensor output.Posx px"].raw
    item["y_pos_px"] = message["Sensor output.Posy px"].raw
    item["angle_fine"] = message["Sensor output.Angle fine"].raw / 100.0
    item["cnt"] = cnt
    cnt += 1
    measurements.append(item)


def capture_candump_output(dt):
    try:
        # Execute the candump command and capture the output
        process = subprocess.Popen(
            ["candump", "-ta", "-H", "can0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,  # Ensures the output is in string format
        )

        output_lines = []

        # Record the start time
        start_time = time.time()

        # Read output line by line until time limit is reached
        while True:
            # Check if the time limit has been exceeded
            elapsed_time = time.time() - start_time
            if elapsed_time > dt:
                # Time limit exceeded, terminate the process
                process.terminate()
                break

            # Use a non-blocking read with a timeout
            # Set a short timeout to prevent blocking indefinitely
            try:
                # Read a line from the process output
                line = process.stdout.readline()
                if line:
                    output_lines.append(line.strip())
                else:
                    # If no output, sleep briefly to prevent high CPU usage
                    time.sleep(0.01)
            except Exception as e:
                # Handle any exceptions during reading
                print(f"An error occurred while reading output: {e}")
                break

        # Ensure the process has terminated
        process.wait()

        # Read any remaining output after termination
        remaining_output = process.stdout.read()
        if remaining_output:
            output_lines.extend(remaining_output.strip().split("\n"))

        return output_lines

    except Exception as e:
        print(f"An error occurred: {e}")
        return []


def find_frame_occurrences_between_080(candump_output, target_frame_id):
    """
    Identifies occurrences where there are no frames with 'target_frame_id' or more than one frame with 'target_frame_id'
    between two '080' frames in the CAN bus data.

    Args:
        candump_output (list of str): List of strings representing the candump output.
        target_frame_id (str): The frame ID to look for between '080' frames (e.g., '184').

    Returns:
        None
    """
    count_target = 0
    occurrences_no_target = []
    occurrences_multiple_target = []
    time_080_prev = None  # Time of the previous '080' frame

    for line in candump_output:
        # Strip leading/trailing whitespace
        line = line.strip()
        if not line:
            continue  # Skip empty lines

        # Split the line into parts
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
    print(f"Occurrences with no '{target_frame_id}' frames between '080's:")
    for start_time, end_time in occurrences_no_target:
        print(
            f"No '{target_frame_id}' frames between '080's from {start_time} to {end_time}"
        )

    print(
        f"\nOccurrences with more than one '{target_frame_id}' frames between '080's:"
    )
    for start_time, end_time, count in occurrences_multiple_target:
        print(
            f"{count} '{target_frame_id}' frames between '080's from {start_time} to {end_time}"
        )


def main():
    global cnt
    global measurements
    parser = argparse.ArgumentParser(description="DataMatrix decoding script.")
    parser.add_argument("--node_id", type=int, required=True, help="Node ID")
    parser.add_argument(
        "--filename", type=str, required=True, help="Output image filename"
    )
    parser.add_argument(
        "--rail_position",
        type=check_rail_position,
        default=1050,
        help="Rail position in mm (0-2000, default: 1050)",
    )
    args = parser.parse_args()

    node_id = args.node_id
    filename = args.filename
    rail_position = args.rail_position

    logger.info("Start")
    network = canopen.Network()
    network.connect(channel="can0", bustype="socketcan")
    node = network.add_node(node_id, "./tests/ALLCAN-DATAMATRIX.eds")

    frame_servo = FlowServo(
        network, SYNC_TIME, servo_config, eds="./cia402/flowservo.eds"
    )
    network.sync.start(0.1)
    if False:
        frame_servo.canopen_init()
        frame_servo.canopen_node.sdo["digital input control"][
            "special function enable"
        ].raw = 0x07
        network.sync.start(SYNC_TIME)
        frame_servo.init_402()
        frame_reset(frame_servo)
        frame_move(frame_servo, 0)
        frame_move(frame_servo, rail_position)
        time.sleep(0.5)

        print("Arrived at position")

    print("Set the parameters")
    node.nmt.state = "PRE-OPERATIONAL"
    node.sdo[0x2111][5].raw = 16
    node.sdo[0x2111][6].raw = 23
    node.sdo[0x2111][7].raw = 2300
    # node.sdo[0x2111][8].raw=300
    node.sdo[0x2111][9].raw = 100
    node.sdo[0x2111][0xC].raw = 23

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

    node.tpdo[2].add_variable('Sensor output","Posx mm')  # 2 bytes
    node.tpdo[2].add_variable('Sensor output","Posy mm')  # 2 bytes
    node.tpdo[2].add_variable('Sensor output","Distance mm')  # 2 bytes
    node.tpdo[2].trans_type = 1
    node.tpdo[2].enabled = True

    node.tpdo[3].add_variable('Sensor output","Encoded string short')
    node.tpdo[3].trans_type = 1
    node.tpdo[3].enabled = True

    # Save new configuration (node must be in pre-operational)
    node.tpdo.save()
    # node.tpdo[1].add_callback(tpdo_callback)
    time.sleep(0.01)

    cnt = 0
    measurements = []

    print("Collect 10s of data")
    node.nmt.state = "OPERATIONAL"
    # Capture the output
    candump_output = capture_candump_output(10)

    node.nmt.state = "PRE-OPERATIONAL"
    find_frame_occurrences_between_080(candump_output, "184")
    find_frame_occurrences_between_080(candump_output, "284")
    find_frame_occurrences_between_080(candump_output, "384")

    filename = "./tmp/candump.log"
    try:
        with open(filename, "w") as file:
            for line in candump_output:
                file.write(line + "\n")
        print(f"candump output has been saved to '{filename}'.")
    except Exception as e:
        print(f"An error occurred while saving to file: {e}")

    # print(f"got {cnt} items")
    # print(f"measurements[0]={measurements[0]}")
    # print(f"measurements[1]={measurements[2]}")
    # print(f"measurements[{cnt-1}]={measurements[cnt-1]}")

    network.disconnect()
    return

    # Extract time stamps from the measurements
    time_stamps = [measurement["time"] for measurement in measurements]

    # Compute time differences between consecutive measurements
    dts = [t2 - t1 for t1, t2 in zip(time_stamps[:-1], time_stamps[1:])]

    # Calculate the average time difference
    avg_dt = sum(dts) / len(dts)
    print(f"Average dt: {avg_dt:.6f} seconds")

    # Define thresholds
    epsilon = 0.1  # 10%

    # Threshold for "almost zero"
    zero_threshold = (
        epsilon * avg_dt
    )  # dt less than this value is considered "almost zero"

    # Thresholds for "almost double"
    double_lower = 2 * avg_dt * (1 - epsilon)  # Lower bound (90% of double avg_dt)
    double_upper = 2 * avg_dt * (1 + epsilon)  # Upper bound (110% of double avg_dt)

    # Find indices where dt is "almost zero" or "almost double"
    almost_zero_indices = [i for i, dt in enumerate(dts) if dt < zero_threshold]
    almost_double_indices = [
        i for i, dt in enumerate(dts) if double_lower <= dt <= double_upper
    ]

    # Print points where dt is "almost zero"
    print("\nPoints where dt is almost zero:")
    for i in almost_zero_indices:
        print(f"Index {i} (Measurements {i} and {i+1}): dt = {dts[i]:.6f} seconds")

    # Print points where dt is "almost double the average dt"
    print("\nPoints where dt is almost double the average dt:")
    for i in almost_double_indices:
        print(f"Index {i} (Measurements {i} and {i+1}): dt = {dts[i]:.6f} seconds")

    logger.info("End")


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
