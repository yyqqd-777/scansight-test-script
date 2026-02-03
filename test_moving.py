import canopen
import time
import argparse
import os
import sys
import threading
import logging
from loguru import logger
import struct

from shared import AllcanDm, Rail, add_dm_shared_arguments, get_labels


dm_print_thrad_run = True


def uint64_to_string(value, byteorder="big", encoding="ascii"):
    byte_sequence = value.to_bytes(8, byteorder=byteorder)
    string_value = byte_sequence.decode(encoding, errors="ignore").strip("\x00")
    return string_value


def dm_print_thrad(dm: AllcanDm, move_count: int):
    global dm_print_thrad_run
    count = 0
    vaild_count = 0
    logger.info("DM Print Thread Started")

    while dm_print_thrad_run:
        try:
            timestamp = dm.node.tpdo[4].wait_for_reception(timeout=3)

            if timestamp is None:
                continue

            reading = {}

            reading["status"] = dm.node.tpdo[1]["Sensor output.Status"].raw

            reading["Fast_Point_Num"] = dm.node.tpdo[2][
                "Sensor output.FAST Point Count"
            ].raw
            reading["NMS_Point_Num"] = dm.node.tpdo[2][
                "Sensor output.NMS Point Count"
            ].raw

            reading["label_8-15"] = dm.node.tpdo[3][
                "Sensor output.Encoded string 8-15"
            ].raw

            reading["Computation Time ms"] = dm.node.tpdo[4][
                "Sensor output.Computation Time ms"
            ].raw
            reading["Age ms"] = dm.node.tpdo[4]["Sensor output.Age ms"].raw

            # Convert and decode
            label_8_15_str = uint64_to_string(reading["label_8-15"])[::-1]
            reading["label"] = f"{label_8_15_str}"

            count += 1
            if reading["status"] == 0:
                vaild_count += 1

            result = ""
            if reading["status"] == 0:
                result = f"Label: {reading['label']} "
            else:
                result = f"NoRead "

            # logger.info(
            #     f"Move {move_count} "
            #     + result
            #     + f"Fast_Point_Num: {reading['Fast_Point_Num']} NMS_Point_Num: {reading['NMS_Point_Num']} decode_time: {reading['Computation Time ms']}"
            # )
        except KeyboardInterrupt:
            break
        except Exception as e:
            logger.error(f"Error reading data: {e}")
        time.sleep(0.01)

    logger.info("DM Print Thread Ended")


status = 0
fast_point_num = 0
nms_point_num = 0
lablel_0_7 = ""
lablel_8_15 = ""
decode_time_ms = 0

data_dict_list = []


def tpdo1_callback(pdo):
    global status
    # 处理 TPDO1 数据的逻辑
    # 其他处理逻辑...
    status = pdo.data[0]


def tpdo2_callback(pdo):
    global fast_point_num, nms_point_num
    fast_point_num = struct.unpack_from("<L", pdo.data, 0)[0]
    nms_point_num = struct.unpack_from("<L", pdo.data, 4)[0]
    # 处理 TPDO2 数据的逻辑
    # 其他处理逻辑...
    pass


def tpdo3_callback(pdo):
    # 处理 TPDO3 数据的逻辑
    global lablel_8_15
    # 其他处理逻辑...
    lablel_8_15 = pdo.data[:-1].decode("ascii")
    pass


def tpdo4_callback(pdo):
    # 处理 TPDO4 数据的逻辑
    global decode_time_ms
    decode_time_ms = pdo.data[-1]

    if dm_print_thrad_run:
        data_dir = {}
        data_dir["decode_time_ms"] = decode_time_ms
        data_dir["status"] = status
        data_dir["fast_point_num"] = fast_point_num
        data_dir["nms_point_num"] = nms_point_num
        data_dir["lablel_8_15"] = lablel_8_15
        data_dict_list.append(data_dir)
    pass


def logging_dm_data(move_count: int):
    global data_dict_list
    for data in data_dict_list:
        status = data["status"]
        fast_point_num = data["fast_point_num"]
        nms_point_num = data["nms_point_num"]
        lablel_8_15 = data["lablel_8_15"]
        decode_time_ms = data["decode_time_ms"]
        result = ""
        if status == 0:
            result = f"Label: {lablel_8_15} "
        else:
            result = f"NoRead "
        logger.info(
            f"Move {move_count} "
            + result
            + f"Fast_Point_Num: {fast_point_num} NMS_Point_Num: {nms_point_num} decode_time: {decode_time_ms}"
        )


def main():
    global dm_print_thrad_run
    global data_dict_list
    logging.getLogger("canopen").setLevel(logging.DEBUG)
    logger.remove()
    logger.add(
        sys.stderr,
        level="INFO",
        filter=lambda record: not record["name"].startswith(("canopen.lss", "cia402")),
    )
    logger.add(
        sys.stderr,
        level="DEBUG",
        filter=lambda record: record["name"].startswith(("canopen.lss", "cia402")),
    )

    # 创建 handler（输出到文件）
    file_handler = logging.FileHandler("app.log", encoding="utf-8", mode="w")
    file_handler.setLevel(logging.INFO)
    # 定义日志格式
    formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
    logger.add(file_handler)

    parser = argparse.ArgumentParser(description="LED testing script.")
    add_dm_shared_arguments(parser)
    parser.add_argument("--rail-speed", type=int, required=True, help="1000 to 4000")
    parser.add_argument("--n-loops", type=int, required=True, help="10")

    args = parser.parse_args()

    interface = args.interface
    rail_speed = args.rail_speed
    n_loops = args.n_loops
    node_id = args.node_id
    eds_filename = args.eds_filename

    logger.info("Start")

    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    network.add_node(node_id, eds_filename)
    dm = AllcanDm(network, args, False)

    rail = Rail(network)

    rail.frame_servo.save_pp_mode_target_velocity(rail_speed)

    rail.frame_reset()
    dm.node.nmt.state = "OPERATIONAL"
    rail.frame_move(10)
    dm.start_tpdo_reading_for_corner_test()
    dm.add_tpdo_callback(1, tpdo1_callback)
    dm.add_tpdo_callback(2, tpdo2_callback)
    dm.add_tpdo_callback(3, tpdo3_callback)
    dm.add_tpdo_callback(4, tpdo4_callback)

    dm.node.nmt.state = "OPERATIONAL"
    time.sleep(5)
    rail.frame_servo.save_pp_mode_target_velocity(rail_speed)
    move_count = 0
    for i in range(n_loops):
        move_count += 1
        logger.info("DM Print Thread Started")
        dm_print_thrad_run = True
        rail.frame_move(2010)
        dm_print_thrad_run = False
        logging_dm_data(move_count)
        data_dict_list = []
        logger.info("DM Print Thread Ended")

        move_count += 1
        logger.info("DM Print Thread Started")
        dm_print_thrad_run = True
        rail.frame_move(10)
        dm_print_thrad_run = False
        logging_dm_data(move_count)
        data_dict_list = []
        logger.info("DM Print Thread Ended")
    network.disconnect()

    logger.info("End")


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
