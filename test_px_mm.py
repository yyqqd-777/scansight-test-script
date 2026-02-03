import canopen
import time
import argparse
import os
import sys
import threading
import csv
from loguru import logger
from find_dm import get_dm_list, frame_move, frame_reset, SYNC_TIME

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


def read_pgm_image(node, filename, use_block_transfer):
    """
    Reads the image from the device and saves it as a PGM file.

    Args:
        node: The CANopen node.
        filename (str): The path to save the PGM image.
    """
    image_size_bytes = 0
    while image_size_bytes == 0:
        time.sleep(0.01)
        image_size_bytes = node.sdo["Get Image"]["Image size bytes"].raw

    image_w = node.sdo["Get Image"]["Image Width"].raw
    image_h = node.sdo["Get Image"]["Image Height"].raw

    num_pixels = image_w * image_h

    print(f"Image requested")
    print(f"Image size = {image_size_bytes} bytes")
    print(f"Image resolution = {image_w} W x {image_h} H")

    print(f"Get image using block transfer? {use_block_transfer}")
    t0 = time.time()
    with node.sdo["Get Image"]["Image Data"].open(
        "rb", block_transfer=use_block_transfer
    ) as infile:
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


def write_to_csv(filename, x_rail, x_px, y_px, x_mm, y_mm):
    # Open the file in write mode
    with open(filename, mode="w", newline="") as file:
        writer = csv.writer(file)

        # Write the header
        # writer.writerow(["X Rail", "X Position (px)", "Y Position (px)", "X Position (mm)", "Y Position (mm)"])

        # Write the data rows
        for i in range(len(x_rail)):
            writer.writerow([x_rail[i], x_px[i], y_px[i], x_mm[i], y_mm[i]])


def main():
    global data
    global f_servo

    logger.remove()
    logger.add(sys.stderr, level="WARNING")
    logger.info("Start")

    parser = argparse.ArgumentParser(description="DataMatrix decoding script.")
    parser.add_argument("--node_id", type=int, required=True, help="Node ID")
    parser.add_argument("--eds-filename", type=str, required=True, help="ALLCAN-DM eds")
    parser.add_argument(
        "--threshold",
        type=int,
        default=2400,
        help="Convolution Threshold - typically 1900-2500, default:2400",
    )
    parser.add_argument(
        "--led", type=int, default=22, help="LED power - typically 20-24, default:22"
    )
    args = parser.parse_args()

    node_id = args.node_id
    eds_filename = args.eds_filename
    led = args.led
    threshold = args.threshold

    dm_list = {}
    dm_list = get_dm_list(node_id, eds_filename, threshold, led)

    print(f"There are {len(dm_list)} codes:")
    cnt = 1
    for label in dm_list:
        dm = dm_list[label]
        pos = dm["pos_rail"]
        print(f"{cnt} - {label} at rail position {pos:.0f} mm")
        cnt += 1

    network = canopen.Network()
    network.connect(channel="can0", bustype="socketcan")

    frame_servo = FlowServo(
        network, SYNC_TIME, servo_config, eds="./cia402/flowservo.eds"
    )
    f_servo = frame_servo
    frame_servo.canopen_init()
    frame_servo.canopen_node.sdo["digital input control"][
        "special function enable"
    ].raw = 0x07
    network.sync.start(SYNC_TIME)
    frame_servo.init_402()

    node = network.add_node(node_id, eds_filename)
    print("Set configuration")
    node.sdo["Sensor configuration"]["Convolution threshold"].raw = threshold
    node.sdo["Sensor configuration"]["Exposure"].raw = 300
    node.sdo["Sensor configuration"]["Nominal distance mm"].raw = 100
    node.sdo["Sensor configuration"]["LED power control"].raw = led
    time.sleep(5)
    node.nmt.state = "OPERATIONAL"

    frame_reset(frame_servo)

    for label in dm_list.keys():
        dm = dm_list[label]
        print(f"Send camera to label {dm['label']} at {dm['pos_rail']}")
        frame_move(frame_servo, dm["pos_rail"])
        node.sdo["Sensor configuration"]["LED power control"].raw = led - 1
        node.sdo["Sensor configuration"]["LED power control"].raw = led
        pos_rail = dm["pos_rail"]
        x_rail = []
        x_px = []
        y_px = []
        x_mm = []
        y_mm = []

        while node.sdo["Sensor output"]["Status"].raw == 0:
            pos_rail -= 1
            frame_move(frame_servo, pos_rail)
            time.sleep(0.1)

        pos_rail -= 5
        frame_move(frame_servo, pos_rail)

        while node.sdo["Sensor output"]["Status"].raw == 1:
            pos_rail += 0.1
            frame_move(frame_servo, pos_rail)
            time.sleep(0.1)

        p_x0 = pos_rail
        while pos_rail - p_x0 < 200:
            x_rail.append(pos_rail)
            x_px.append(node.sdo["Sensor output"]["Posx px"].raw)
            y_px.append(node.sdo["Sensor output"]["Posy px"].raw)
            x_mm.append(node.sdo["Sensor output"]["Posx mm x10"].raw / 10)
            y_mm.append(node.sdo["Sensor output"]["Posy mm x10"].raw / 10)
            pos_rail += 1
            frame_move(frame_servo, pos_rail)
            time.sleep(0.5)

        write_to_csv("tmp/sensor_output.csv", x_rail, x_px, y_px, x_mm, y_mm)
        break

    frame_move(frame_servo, 0)

    network.disconnect()

    logger.info("End")


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
