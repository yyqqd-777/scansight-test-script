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


def main():
    # Remove the default handler
    logger.remove()
    logger.add(sys.stderr, level="WARNING")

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

    node.nmt.state = "PRE-OPERATIONAL"
    cnt = 0
    pairs = {5: 16, 6: 23, 7: 2300, 9: 100, 0xC: 23}
    for subidex in pairs.keys():
        while True:
            try:
                print(f"setting node.sdo[0x2111][{subidex}].raw = {pairs[subidex]}")
                node.sdo[0x2111][subidex].raw = pairs[subidex]
                time.sleep(0.1)
                break
            except:
                cnt += 1
                print(f"{cnt} - SDO failed... try again")
                if cnt > 5:
                    print("SDO failed too many times.,, I give up")
                    raise
    node.nmt.state = "OPERATIONAL"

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

    dm_sizes_mm = [10, 15, 20, 23, 30, 40, 45]

    for dm_size_mm in dm_sizes_mm:
        node.sdo[0x2111][6].raw = dm_size_mm
        time.sleep(10)
        positions = [0, 1050]
        for pos in positions:
            frame_move(frame_servo, pos)
            time.sleep(0.1)
            cnt = 0
            while True:
                try:
                    status = node.sdo[0x2110][1].raw  # status
                    x_px = node.sdo[0x2110][4].raw
                    y_px = node.sdo[0x2110][5].raw
                    angle_fine = node.sdo[0x2110][7].raw / 100.0
                    print(
                        f"dm_size (mm) = {dm_size_mm} - Pos={pos:4}: status= {status:1} - ({x_px:3} , {y_px:3})  {angle_fine} degrees"
                    )
                    break
                except:

                    print(f"{cnt} - SDO failed - try again")
                    cnt += 1
                    if cnt > 10:
                        print(f"SDO failed too many times - i give up")
                        raise

    network.disconnect()

    logger.info("End")


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
