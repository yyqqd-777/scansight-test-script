import canopen
import time
import argparse
import os
import sys
import threading
import logging
import random
import math
import statistics
from loguru import logger

from shared import AllcanDm, Rail, add_dm_shared_arguments


def get_labels(args):
    theta_degrees = 0

    interface = args.interface
    logger.warning(f"interface: {interface}")

    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")

    logger.warning(f"will create rail")
    rail = Rail(network)

    dm = AllcanDm(network, args)
    logger.warning(f"will start tpdos")
    dm.start_tpdo_readings(rail)  # start_tpdo_readings(rail)
    logger.warning("tpdos started")

    data = []
    for i in range(1):
        rail.frame_servo.save_pp_mode_target_velocity(2000)
        rail.frame_move(0)
        rail.frame_servo.save_pp_mode_target_velocity(5)
        dm.node.nmt.state = "OPERATIONAL"
        dm.data = []
        rail.frame_move(2000)
        dm.node.nmt.state = "PRE-OPERATIONAL"
        for d in dm.data:
            data.append(d.copy())
        dm.data = []

    rail.frame_servo.save_pp_mode_target_velocity(2000)
    rail.frame_move(0)

    # Initialize an empty dictionary
    labels = {}

    for reading in data:
        label = reading["label"]
        if label not in labels:
            labels[label] = []
        labels[label].append(reading)

    dms = {}

    theta_rad = math.radians(theta_degrees)  # Convert degrees to radians
    for label in labels:
        # Clockwise Rotation angle in degrees and radians

        label_positions = []
        for reading in labels[label]:
            pos_rail = reading["pos_rail"]
            x_mm = reading["x_mm"]
            y_mm = reading["y_mm"]

            # Adjust x_mm for camera rotation
            x_prime = x_mm * math.cos(theta_rad) + y_mm * math.sin(theta_rad)
            label_position = pos_rail + x_prime
            # print(f"label: {reading['label']} pos_rail={pos_rail} x_mm={x_mm} rail+x={pos_rail+x_mm}" )
            label_positions.append(label_position)

        # Calculate the average label position

        average_label_position = sum(label_positions) / len(label_positions)

        # Calculate the standard deviation
        mean = average_label_position
        variance = sum((lp - mean) ** 2 for lp in label_positions) / len(
            label_positions
        )
        std_dev = math.sqrt(variance)
        logger.info(f"label: {label} mean: {mean:.1f} mm std={std_dev:.1f} mm")
        dms[label] = {}
        dms[label]["pos_rail"] = mean
        dms[label]["label"] = label
        dms[label]["theta"] = theta_degrees

    dms_list = list(dms.values())
    dms_list_sorted = sorted(dms_list, key=lambda x: x["pos_rail"])
    dms = dms_list_sorted

    logger.info(f"Total known labels: {len(dms)}")
    
    rail.frame_move(0)
    network.disconnect()

    return dms


def get_rail_pos(reading, dms):
    dm = None
    for d in dms:
        if d["label"] == reading["label"]:
            dm = d
            break

    if dm is None:
        return None
    pos = dm["pos_rail"] - reading["x_mm"]
    return pos


def main():
    logging.getLogger("canopen").setLevel(logging.WARNING)
    logger.remove()
    logger.add(
        sys.stderr,
        level="INFO",
        filter=lambda record: not record["name"].startswith(("canopen.lss", "cia402")),
    )
    logger.add(
        sys.stderr,
        level="WARNING",
        filter=lambda record: record["name"].startswith(("canopen.lss", "cia402")),
    )

    parser = argparse.ArgumentParser(description="LED testing script.")
    add_dm_shared_arguments(parser)
    parser.add_argument("--rail-speed", type=int, required=True, help="1000 to 4000")
    parser.add_argument("--n-loops", type=int, required=True, help="10")

    args = parser.parse_args()

    interface = args.interface
    rail_speed = args.rail_speed
    n_loops = args.n_loops

    logger.info("Start")

    labels = get_labels(args)

    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    rail = Rail(network)
    rail.frame_servo.save_pp_mode_target_velocity(2000)
    dm = AllcanDm(network, args)

    points = []

    while len(points) < 100:
        dest = int(random.uniform(100, 1900))
        rail.frame_servo.save_pp_mode_target_velocity(2000)
        rail.frame_move(dest - 30)
        time.sleep(0.1)
        rail.frame_servo.save_pp_mode_target_velocity(20)
        rail.frame_move(dest)
        time.sleep(0.5)
        t0 = time.time()
        timeout = False
        while True:
            reading = dm.get_dm_reading_sdo()
            if reading["status"] == 0:
                break
            time.sleep(0.01)
            tries += 1
            if time.time() - t0 > 1:
                logger.error(
                    f"Point {len(points)+1} could not read datamatrix at position {dest} mm - reading: {reading}"
                )
                timeout = True
                break
        if timeout:
            continue

        pp = []
        t0 = time.time()
        unknown_label = False
        while True:
            reading = dm.get_dm_reading_sdo()
            if reading["status"] == 0:
                p = get_rail_pos(reading, labels)
                if p is not None:
                    pp.append(p)
                else:
                    logger.warning(
                        f"Point {len(points)+1} unknown label at position {dest} mm - reading: {reading}"
                    )
                    unknown_label = True
                    break
                if len(pp) > 100:
                    break
            else:
                if time.time() - t0 > 5:
                    logger.error(
                        f"Point {len(points)+1} could not read datamatrix at position {dest} mm - reading: {reading}"
                    )
                    timeout = True
                    break
            time.sleep(0.01)
        if timeout or unknown_label:
            continue

        mean = statistics.mean(pp)
        std_dev = statistics.stdev(pp)

        logger.info(
            f"{len(points)+1} rail pos: {dest}  measured pos={mean:.1f} mm std={std_dev:.1f} mm - error: {(mean-dest):.1f} mm"
        )
        points.append(
            {"dest": dest, "meas": mean, "std": std_dev, "error": mean - dest}
        )

    rail.frame_servo.save_pp_mode_target_velocity(2000)
    rail.frame_move(0)

    # Extract errors
    errors = [point["error"] for point in points]
    abs_errors = [abs(point["error"]) for point in points]

    # Calculate average error and standard deviation of errors
    average_error = statistics.mean(errors)
    std_error = statistics.stdev(errors)
    average_abs_error = statistics.mean(abs_errors)
    std_abs_error = statistics.stdev(abs_errors)

    logger.info(f"Average Error: {average_error:.1f} mm")
    logger.info(f"Standard Deviation of Error: {std_error:.1f} mm")
    logger.info(f"Average |Error|: {average_abs_error:.1f} mm")
    logger.info(f"Standard Deviation of |Error|: {std_abs_error:.1f} mm")    
    logger.info("Finished!")
    network.disconnect()


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
