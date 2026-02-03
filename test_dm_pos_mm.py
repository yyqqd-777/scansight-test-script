import canopen
import time
import argparse
import struct
import requests
import os
import sys
import threading
import socket
import random
import json
from numpy import sin, cos, pi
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
    "max velocity": 4000,
    "coefficient": 133.3333,
    "direction": 1,
    "home speed": 500,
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


f_servo = None
data = []
next_data = None
tpdo_next_state = 0


def read_dm_tpdo_1(message):
    global f_servo
    global next_data
    global tpdo_next_state

    next_data = None

    # if(tpdo_next_state!=0):
    #    print(f"Wrong tpdo_state: {tpdo_next_state} - reset and skip reading")
    #    tpdo_next_state=-1
    #    return

    x_position_px = message["Sensor output.Posx px"].raw
    y_position_px = message["Sensor output.Posy px"].raw
    status = message["Sensor output.Status"].raw
    angle_fine = message["Sensor output.Angle fine"].raw / 100.0

    status = not (angle_fine == 0 and y_position_px == 0 and x_position_px == 0)
    if status:
        tpdo_next_state = 3
        pos = f_servo.get_actual_position()
        vel = f_servo.get_actual_velocity()
        next_data = {}
        next_data["posx px"] = x_position_px
        next_data["posy px"] = y_position_px
        next_data["angle"] = angle_fine
        next_data["pos_rail"] = pos
        next_data["vel_rail"] = vel
    else:
        tpdo_next_state = 0
        next_data = None


def read_dm_tpdo_3(message):
    global next_data
    global tpdo_next_state

    if tpdo_next_state != 3:
        tpdo_next_state = 0
        next_data = None
        return

    if message["Sensor output.Encoded string short"].raw:
        code = message["Sensor output.Encoded string short"].raw
        code_bytes = struct.pack(
            "<Q", code
        )  # '<Q' means little-endian 64-bit unsigned integer
        code_str = code_bytes.decode("utf-8").rstrip("\x00")  # Strip null terminators
        code_str = code_str.split("\x00")[0]
        next_data["string_0_7"] = code_str
        tpdo_next_state = 4
    else:
        tpdo_next_state = 0
        next_data = None


def read_dm_tpdo_4(message):
    global data
    global next_data
    global tpdo_next_state

    if tpdo_next_state != 4:
        tpdo_next_state = 0
        next_data = None
        return

    if message["Sensor output.Encoded string 8-15"].raw:
        code = message["Sensor output.Encoded string 8-15"].raw
        code_bytes = struct.pack(
            "<Q", code
        )  # '<Q' means little-endian 64-bit unsigned integer
        code_str = code_bytes.decode("utf-8").rstrip("\x00")  # Strip null terminators
        code_str = code_str.split("\x00")[0]
        next_data["string_8_15"] = code_str
        data.append(next_data)

    tpdo_next_state = 0
    next_data = None


def find_datamatrix(eds_filename, node_id):
    global f_servo
    global data

    network = canopen.Network()
    network.connect(channel="can0", bustype="socketcan")
    print(f"node = network.add_node(node_id={node_id}, eds_filename={eds_filename})")
    node = network.add_node(node_id, eds_filename)
    sensor_config(node)

    # frame_move(frame_servo, 0)
    servo_config_local = servo_config.copy()
    servo_config_local["max velocity"] = 2000  # 10cm/s
    # frame_move(frame_servo, 0)
    frame_servo = FlowServo(
        network, SYNC_TIME, servo_config_local, eds="./cia402/flowservo.eds"
    )

    frame_servo.canopen_init()
    frame_servo.canopen_node.sdo["digital input control"][
        "special function enable"
    ].raw = 0x07
    network.sync.start(SYNC_TIME)
    frame_servo.init_402()
    frame_reset(frame_servo)
    time.sleep(0.5)
    f_servo = frame_servo
    node.tpdo[1].add_callback(read_dm_tpdo_1)
    node.tpdo[3].add_callback(read_dm_tpdo_3)
    node.tpdo[4].add_callback(read_dm_tpdo_4)

    node.nmt.state = "OPERATIONAL"
    frame_move(frame_servo, 0)
    time.sleep(0.5)
    data = []
    time.sleep(0.1)
    frame_move(frame_servo, 2000)
    frame_move(frame_servo, 0)
    node.nmt.state = "PRE-OPERATIONAL"
    time.sleep(0.5)

    print(f"data has {len(data)} entries")
    datamatrix_list = {}
    cnt_item = 0
    for item in data:
        cnt_item += 1
        if "string_0_7" not in item:
            print("item has no string")
            continue
        if "string_8_15" not in item:
            print("item has no string2")
            continue

        item["string"] = f'{item["string_0_7"]}{item["string_8_15"]}'
        if item["string"] not in datamatrix_list:
            item["min_rail"] = item["pos_rail"]
            item["max_rail"] = item["pos_rail"]
            datamatrix_list[item["string"]] = item.copy()

        datamatrix = datamatrix_list[item["string"]]

        if item["pos_rail"] < datamatrix["min_rail"]:
            datamatrix["min_rail"] = item["pos_rail"]
        if item["pos_rail"] > datamatrix["max_rail"]:
            datamatrix["max_rail"] = item["pos_rail"]

    cnt = 1

    for datamatrix_str in datamatrix_list:
        datamatrix = datamatrix_list[datamatrix_str]
        for idx in datamatrix:
            print(
                f"datamatrix[{idx}] = {datamatrix[idx]}  - type(datamatrix[{idx}]={type(datamatrix[idx])}"
            )
        datamatrix["pos_rail"] = (datamatrix["max_rail"] + datamatrix["min_rail"]) / 2
        frame_move(frame_servo, datamatrix["pos_rail"])
        p = datamatrix["pos_rail"]
        print(f"{cnt} at {p} mm")
        cnt += 1

    frame_move(frame_servo, 5)

    network.disconnect()
    return datamatrix_list


def sensor_config(node):
    node.nmt.state = "PRE-OPERATIONAL"
    node.sdo["Sensor configuration"]["Datamatrix type"].raw = 16
    node.sdo["Sensor configuration"]["Datamatrix size mmx10"].raw = 23
    node.sdo["Sensor configuration"]["Convolution threshold"].raw = 2400
    # node.sdo[0x2111][8].raw=300
    node.sdo["Sensor configuration"]["Nominal distance mm"].raw = 100
    node.sdo["Sensor configuration"]["LED power control"].raw = 23
    time.sleep(1)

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

    node.tpdo[3].add_variable("Sensor output", "Encoded string short")
    node.tpdo[3].trans_type = 1
    node.tpdo[3].enabled = True

    node.tpdo[4].add_variable("Sensor output", "Encoded string 8-15")
    node.tpdo[4].trans_type = 1
    node.tpdo[4].enabled = True

    # Save new configuration (node must be in pre-operational)
    node.tpdo.save()
    time.sleep(0.1)
    node.nmt.state = "OPERATIONAL"


def main():
    global data
    global f_servo
    # Remove the default handler

    config = {5: 16, 6: 23, 7: 2300, 9: 100, 0xC: 23}
    logger.remove()
    logger.add(sys.stderr, level="WARNING")

    parser = argparse.ArgumentParser(description="DataMatrix decoding script.")
    parser.add_argument("--node_id", type=int, required=True, help="Node ID")
    parser.add_argument("--eds-filename", type=str, required=True, help="ALLCAN-DM eds")
    parser.add_argument("--n-loops", type=int, required=True, help="Number of loops")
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
    n_loops = args.n_loops

    logger.info("Start")
    datamatrix_list = find_datamatrix(eds_filename, node_id)
    print(f"There are {len(datamatrix_list)} codes:")
    cnt = 1
    for code in datamatrix_list:
        s = datamatrix_list[code]["string"]
        pos = datamatrix_list[code]["pos_rail"]
        print(f"{cnt} - {s} at rail position {pos:.0f} mm")
        cnt += 1

    network = canopen.Network()
    network.connect(channel="can0", bustype="socketcan")
    node = network.add_node(node_id, eds_filename)
    sensor_config(node)
    node.nmt.state = "PRE-OPERATIONAL"
    time.sleep(0.1)
    node.tpdo[1].enabled = False
    node.tpdo[2].enabled = False
    node.tpdo[3].enabled = False
    node.tpdo[4].enabled = False
    node.tpdo.save()
    time.sleep(0.1)
    node.nmt.state = "OPERATIONAL"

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
    frame_reset(frame_servo)
    frame_move(frame_servo, 0)

    datamatrix_list = dict(
        sorted(datamatrix_list.items(), key=lambda item: item[1]["pos_rail"])
    )

    for first_datamatrix_label in datamatrix_list:
        break

    frame_move(frame_servo, datamatrix_list[first_datamatrix_label]["pos_rail"])
    node.sdo["Sensor configuration"]["LED power control"].raw = 22
    node.sdo["Sensor configuration"]["LED power control"].raw = 23
    time.sleep(5)

    keys = datamatrix_list.keys()
    keys = list(keys)
    random.shuffle(keys)
    for label in keys:
        dm = datamatrix_list[label]
        cnt = 0
        while True:
            frame_move(frame_servo, dm["pos_rail"])
            time.sleep(0.5)
            while True:
                x_px = node.sdo["Sensor output"]["Posx px"].raw
                y_px = node.sdo["Sensor output"]["Posy px"].raw
                x_mm = node.sdo["Sensor output"]["Posx mm"].raw
                y_mm = node.sdo["Sensor output"]["Posy mm"].raw
                angle = node.sdo["Sensor output"]["Angle fine"].raw / 100
                if x_px and y_px:
                    break

            th = 94 * pi / 180

            x_r = x_mm * cos(th) + y_mm * sin(th)
            y_r = -x_mm * sin(th) + y_mm * cos(th)
            # print(f"px={x_px}, py={y_px}   /  px={x_mm} mm, py={y_mm} mm angle  {angle:2f}  - x_r={x_r} mm y_r={y_r} mm")
            pos_rail = frame_servo.get_actual_position()
            if abs(x_r) > 2:
                print(f'Adjusting dm["pos_rail"]  by {x_r} mm')
                dm["pos_rail"] = dm["pos_rail"] + x_r
            else:
                break
            cnt += 1
            if cnt > 10:
                break

    network.disconnect()

    logger.info("End")


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
