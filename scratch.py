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


def read_pgm_image(node, filename, use_block_transfer):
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

    print(f"Get image using block transfer? {use_block_transfer}")
    t0 = time.time()
    with node.sdo[0x2114][3].open("rb", block_transfer=use_block_transfer) as infile:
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


def main():
    logger.remove()
    logger.add(sys.stdout, level="WARNING")
    parser = argparse.ArgumentParser(description="DataMatrix decoding script.")
    parser.add_argument("--node_id", type=int, required=True, help="Node ID")
    parser.add_argument(
        "--filename", type=str, required=True, help="Output image filename"
    )
    parser.add_argument(
        "--block-transfer", type=int, required=True, help="Use block transfer 0/1"
    )
    parser.add_argument("--eds-file", type=str, required=True, help="eds file")
    parser.add_argument(
        "--has-rail",
        type=int,
        required=False,
        default=1,
        help="Has rail 0 = no, otherwise, yes?",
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
    eds_filename = args.eds_file
    block_transfer = not (args.block_transfer == 0)
    has_rail = not (args.has_rail == 0)

    print(f"Has rail={has_rail}")
    print(f"Use block transfer={block_transfer}")

    logger.info("Start")
    network = canopen.Network()
    network.connect(channel="can0", bustype="socketcan")
    node = network.add_node(node_id, eds_filename)

    if has_rail:
        frame_servo = FlowServo(
            network, SYNC_TIME, servo_config, eds="./cia402/flowservo.eds"
        )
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

    node.nmt.state = "PRE-OPERATIONAL"
    network.sync.stop()
    read_pgm_image(node, filename, block_transfer)
    network.sync.start(SYNC_TIME)

    datamatrix_info = decode_datamatrix(filename)

    if datamatrix_info is not None:
        print("DataMatrix found:")
        for key, value in datamatrix_info.items():
            print(f"{key}: {value}")
    else:
        print("No DataMatrix found in the image.")

    network.disconnect()
    logger.info("End")


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
