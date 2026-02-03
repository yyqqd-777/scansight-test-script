import canopen
import time
import argparse
import sys
from loguru import logger
from datetime import datetime
from shared_test import AllcanDm, add_dm_shared_arguments, SYNC_TIME
from power_control_test import power_step_voltage_mode, power_output_off, power_output_on
import threading

udp_timestamps = set()
can_timestamps = set()
lock = threading.Lock()

# 多设备的配置信息
device_configs = []

# 解析 UDP 数据包
def parse_udp_payload(data: bytes):
    try:
        text = data.decode(errors="ignore").strip("\x00").strip()
        body = text.strip("()")
        if ";" in body:
            fields = body.split(";")
        else:
            fields = body.split(",")
        
        logger.debug(f"原始UDP字段: {fields}")
        processed_fields = []
        for f in fields:
            if f == "":
                processed_fields.append("0")
            else:
                processed_fields.append(f)

        if len(processed_fields) < 8:
            logger.error(f"字段数量不足: {len(processed_fields)}, 期望至少8个")
            logger.error(f"原始数据: {text}")
            logger.error(f"处理后的字段: {processed_fields}")
            raise ValueError(f"Invalid field count: {len(processed_fields)}")

        return {
            "x": float(processed_fields[0]),
            "y": float(processed_fields[1]),
            "angle": float(processed_fields[2]),
            "code": processed_fields[3],
            "codetime": int(processed_fields[4]),
            "decode_complete_time": int(processed_fields[5]),
            "sequence_number": int(processed_fields[6]),
            "exposure_timestamp": int(processed_fields[7]),
            "raw": text,
        }

    except Exception as e:
        logger.error(f"UDP parse error: {data} | {e}")
        return None

# 处理 CAN 数据
def on_can_reading(capture_timestamp):
    with lock:
        can_timestamps.add(capture_timestamp)
        udp_missing = can_timestamps - udp_timestamps
        can_missing = udp_timestamps - can_timestamps

    logger.info(
        f"CAN ts = {can_timestamps} | upd ts = {udp_timestamps}"
        f"UDP缺失 ={ len(udp_missing)} CAN缺失 = {len(can_missing)}"
    )

# UDP 解析线程
def udp_data_parser_thread(dm, udp_port):
    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", udp_port))
    logger.info(f"UDP data parser listening on {udp_port}")
    while True:
        data, addr = sock.recvfrom(1024)
        logger.info(f"Received {data} from {addr}")
        parsed = parse_udp_payload(data)
        if parsed:
            with lock:
                udp_timestamps.add(parsed["decode_complete_time"])

# 设备初始化函数
def initialize_device(config):
    network = canopen.Network()
    network.connect(channel=config['interface'], bustype="slcan")
    node = network.add_node(config['node_id'], config['eds_filename'])
    dm = AllcanDm(network, config)
    dm.start_tpdo_readings_no_callback()

    if config['use_udp_data_parser']:
        udp_thread = threading.Thread(
            target=udp_data_parser_thread,
            args=(dm, config['target_udp_port']),
            daemon=True
        )
        udp_thread.start()

    logger.info(
        f"ALLCAN DM at node {dm.node_id} / hardware: {dm.version} / version: {dm.version} / S/N: 0x{dm.serial_number:x}"
    )
    
    return dm, network

# 主函数
def main():
    global device_configs

    logger.remove()
    parser = argparse.ArgumentParser(description="Multi-device DataMatrix continuous reading script.")
    add_dm_shared_arguments(parser)
    parser.add_argument(
        "--to-logfile",
        action="store_true",
        help="Send log output to a file instead of stdout",
    )
    parser.add_argument(
        "--devices",
        type=str,
        required=True,
        help="JSON string or file with device configurations",
    )
    args = parser.parse_args()

    # 解析多个设备配置（假设是 JSON 格式传递）
    import json
    device_configs = json.loads(args.devices)  # 配置从命令行传入，示例: '[{"node_id": 1, "interface": "can0", ...}, {"node_id": 2, "interface": "can1", ...}]'

    if args.to_logfile:
        log_filename = f"temperature_test_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        logger.add(
            log_filename,
            level="INFO",
            rotation="10 GB",
            retention="100 days",
            compression="zip",
            format="{time} - {level} - {message}",
        )
        print(f"Logging to file: {log_filename}")
    else:
        logger.add(sys.stdout, level="INFO", format="{time} - {level} - {message}")

    devices = []

    # 初始化所有设备
    for config in device_configs:
        dm, network = initialize_device(config)
        devices.append((dm, network))

    try:
        while True:
            for dm, network in devices:
                # 在此循环中处理每个设备的逻辑
                pass  # 这里可以根据需要进行修改，例如收集数据等
            time.sleep(0.01)

    except KeyboardInterrupt:
        pass
    finally:
        for _, network in devices:
            network.disconnect()
        logger.info("End")

if __name__ == "__main__":
    main()
