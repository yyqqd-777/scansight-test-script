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
from numpy import pi, sin, cos
from find_dm import get_dm_list, frame_move, frame_reset, SYNC_TIME

sys.path.append("..")
from cia402 import FlowServo

# Servo configuration
servo_config = {
    "nodeid": 0x7E,
    "control mode": "PROFILED POSITION",
    "acceleration": 11000,
    "deceleration": 11000,
    "max velocity": 500,
    "coefficient": 133.3333,
    "direction": 1,
    "home speed": 300,
    "home offset": 0,
    "home torque": 1000,
}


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
        tpdo_next_state = 2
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


def read_dm_tpdo_2(message):
    global next_data
    global tpdo_next_state

    if tpdo_next_state != 2:
        tpdo_next_state = 0
        next_data = None
        return

    next_data["x_mm"] = message["Sensor output.Posx mm"].raw
    next_data["y_mm"] = message["Sensor output.Posy mm"].raw
    tpdo_next_state = 3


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
        next_data["label"] = f'{next_data["string_0_7"]}{next_data["string_8_15"]}'
        data.append(next_data)

    tpdo_next_state = 0
    next_data = None


def main():
    global data
    global f_servo

    logger.remove()
    logger.add(sys.stderr, level="WARNING")
    logger.info("Start")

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
    led = args.led
    threshold = args.threshold

    dm_list = {}
    dm_list = get_dm_list(node_id, eds_filename, threshold, led)

    # d=[]
    # for i in range(10):
    #     d.append(get_dm_list(node_id,eds_filename,threshold,led))

    # all_pos={}

    # for label in dm_list.keys():
    #     all_pos[label]=[]
    #     for dm in d:
    #         all_pos[label].append(dm[label]["pos_rail"])

    # print(f"all_poos={all_pos}")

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
    frame_reset(frame_servo)

    label = next(iter(dm_list))
    dm = dm_list[label]

    print(
        f"Send camera to label {dm['label']} at {dm['pos_rail']} - we need a target for distance measurement"
    )
    frame_move(frame_servo, dm["pos_rail"])

    node = network.add_node(node_id, eds_filename)
    node.nmt.state = "PRE-OPERATIONAL"
    time.sleep(0.1)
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

    node.tpdo[2].add_variable("Sensor output", "Posx mm")  # 2 bytes
    node.tpdo[2].add_variable("Sensor output", "Posy mm")  # 2 bytes
    node.tpdo[2].add_variable("Sensor output", "Distance mm")  # 2 bytes
    node.tpdo[2].trans_type = 1
    node.tpdo[2].enabled = True

    node.tpdo[3].add_variable("Sensor output", "Encoded string short")
    node.tpdo[3].trans_type = 1
    node.tpdo[3].enabled = True

    node.tpdo[4].add_variable("Sensor output", "Encoded string 8-15")
    node.tpdo[4].trans_type = 1
    node.tpdo[4].enabled = True
    # Save new configuration (node must be in pre-operational)

    node.nmt.state = "OPERATIONAL"
    node.tpdo.save()
    time.sleep(0.1)
    node.tpdo[1].add_callback(read_dm_tpdo_1)
    node.tpdo[2].add_callback(read_dm_tpdo_2)
    node.tpdo[3].add_callback(read_dm_tpdo_3)
    node.tpdo[4].add_callback(read_dm_tpdo_4)
    print("Set configuration")
    node.sdo["Sensor configuration"]["Convolution threshold"].raw = threshold
    node.sdo["Sensor configuration"]["Exposure"].raw = 300
    node.sdo["Sensor configuration"]["Nominal distance mm"].raw = 100
    node.sdo["Sensor configuration"]["LED power control"].raw = led
    time.sleep(5)
    node.nmt.state = "OPERATIONAL"

    frame_move(frame_servo, 0)
    counts = dm_list.copy()

    for c in counts.keys():
        counts[c]["lag_forward"] = []

    counts = dict(sorted(counts.items(), key=lambda item: item[1]["pos_rail"]))
    keys_to_use = ["100000GG102000"]  #  ,"108000GG107000"]
    k = []
    for m in counts.keys():
        k.append(m)

    for label in k:
        if label not in keys_to_use:
            del counts[label]

    print(f"keys left: {counts.keys()}")

    for i in range(n_loops):
        frame_move(frame_servo, 0)
        data = []
        frame_move(frame_servo, 2000)
        for d in data:
            if d["label"] not in keys_to_use:
                continue

            x_mm = d["x_mm"]
            y_mm = d["y_mm"]
            th = 94 * pi / 180
            x_r = x_mm * cos(th) + y_mm * sin(th)
            y_r = -x_mm * sin(th) + y_mm * cos(th)
            x_r = -x_r
            pos_rail = d["pos_rail"]
            pos_reference = dm_list[d["label"]]["pos_rail"]
            delta_pos_rail = pos_rail - pos_reference
            diff = delta_pos_rail - x_r
            speed = d["vel_rail"]  # moving forward. always positive
            if True:
                dt = diff / speed
                print(
                    f"{d['label']} - ref= {pos_reference} pos_rail={pos_rail } delta_pos_rail= {delta_pos_rail}   x_r= {x_r} diff={diff} speed={speed} dt={(dt*1000):.1f}  ms"
                )
                counts[d["label"]]["lag_forward"].append(dt)

        print(f"\n\nResults for {i+1} passes:")

        for label in counts.keys():
            c = counts[label]
            # print(c)
            if len(c["lag_forward"]) == 0:
                continue
            c = counts[label]
            print(
                f"{label:16} Forward : max={max(c['lag_forward'])*1000:.1f} min:{min(c['lag_forward'])*1000:.1f} average:{sum(c['lag_forward'])/len(c['lag_forward'])*1000:.1f}"
            )

    network.disconnect()

    logger.info("End")


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
