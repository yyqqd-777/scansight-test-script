"""
上电 + 等待设备上线测试脚本（从 continuous_reading_multidevice_json_with_power.py 抽取）

用途：
- 控制电源上电
- 连接CAN网络
- 等待指定节点上线（通过NMT状态检测）
"""

import argparse
import logging
import platform
import signal
import sys
import time
import random


import canopen
from Allcandm_test.set_power_parameters import set_voltage_current


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)


# 电源控制参数配置（可通过命令行覆盖）
POWER_CONFIG = {
    "port": "COM3",
    "baudrate": 9600,
    "slave_address": 1,
    "voltage": 24.0,
    "current": 1.0,
    "power_on_delay": 60,
    "device_online_timeout": 120,
}


def safe_exit(signum, frame):
    logger.warning("收到中断信号，退出脚本（不主动断电）")
    sys.exit(0)


def detect_can_bustype(interface):
    """
    根据接口名称和操作系统自动检测CAN总线类型。
    """
    system = platform.system().lower()

    if system == "linux":
        if interface.startswith("can") and interface[3:].isdigit():
            return "socketcan"
        if interface.startswith("/dev/"):
            return "slcan"
        return "socketcan"

    if system == "windows":
        return "slcan"

    if system == "darwin":
        return "slcan"

    return "slcan"


def power_output_on(voltage, current):
    """
    开启电源输出，并设置电压/电流。
    """
    set_voltage_current(
        port=POWER_CONFIG["port"],
        baudrate=POWER_CONFIG["baudrate"],
        slave_address=POWER_CONFIG["slave_address"],
        voltage=voltage,
        current=current,
        power_on=True,
    )
    logger.info(f"[电源控制] 上电 - 电压: {voltage}V, 电流: {current}A")

def power_output_off():
    """
    关闭电源输出（强制 0V / 0A）
    """
    set_voltage_current(
        port=POWER_CONFIG['port'],
        baudrate=POWER_CONFIG['baudrate'],
        slave_address=POWER_CONFIG['slave_address'],
        voltage=0.0,
        current=0.0,
        power_on=False
    )
    logger.info("[电源控制] 断电 - 输出已关闭")

def wait_for_device_online(network, node_ids, eds_filename, timeout=120):
    """
    等待设备上线（通过添加节点并检测NMT状态）。

    返回：
        bool: 所有设备是否都上线
    """
    logger.info(f"等待设备上线 - 节点ID: {node_ids}, 超时时间: {timeout}秒")
    start_time = time.time()
    online_nodes = set()

    for node_id in node_ids:
        try:
            if node_id not in network:
                network.add_node(node_id, eds_filename)
                time.sleep(0.5)
        except Exception as e:
            logger.warning(f"添加节点 {node_id} 到网络时出错: {e}")

    while time.time() - start_time < timeout:
        for node_id in node_ids:
            if node_id in online_nodes:
                continue

            try:
                if node_id in network:
                    node = network[node_id]
                    state = node.nmt.state
                    if state in ["OPERATIONAL", "PRE-OPERATIONAL", "STOPPED"]:
                        online_nodes.add(node_id)
                        logger.info(f"设备 {node_id} 已上线（NMT状态: {state}）")
            except Exception:
                pass

        if len(online_nodes) == len(node_ids):
            logger.info(f"所有设备已上线 - 节点ID: {list(online_nodes)}")
            return True

        time.sleep(0.5)

    not_online = [nid for nid in node_ids if nid not in online_nodes]
    logger.warning(f"设备上线超时 - 已上线: {list(online_nodes)}, 未上线: {not_online}")
    return False


def main():
    signal.signal(signal.SIGINT, safe_exit)
    signal.signal(signal.SIGTERM, safe_exit)

    parser = argparse.ArgumentParser(description="上电 + 等待设备上线测试")
    parser.add_argument("--interface", type=str, default="COM8", help="CAN接口")
    parser.add_argument("--eds", type=str, default="ALLCAN-DATAMATRIX.eds", help="EDS文件路径")
    parser.add_argument("--node-ids", type=str, required=True, help="节点ID列表，逗号分隔，例如: 1,2")
    parser.add_argument("--timeout", type=int, default=POWER_CONFIG["device_online_timeout"], help="设备上线超时（秒）")
    parser.add_argument("--voltage", type=float, default=POWER_CONFIG["voltage"], help="上电电压（V）")
    parser.add_argument("--current", type=float, default=POWER_CONFIG["current"], help="上电电流（A）")
    parser.add_argument("--power-on-delay", type=int, default=POWER_CONFIG["power_on_delay"], help="上电后等待时间（秒）")
    parser.add_argument("--power-port", type=str, default=POWER_CONFIG["port"], help="电源串口")
    parser.add_argument("--power-baudrate", type=int, default=POWER_CONFIG["baudrate"], help="电源串口波特率")
    parser.add_argument("--power-slave-address", type=int, default=POWER_CONFIG["slave_address"], help="电源从站地址")
    args = parser.parse_args()

    POWER_CONFIG["port"] = args.power_port
    POWER_CONFIG["baudrate"] = args.power_baudrate
    POWER_CONFIG["slave_address"] = args.power_slave_address

    node_ids = [int(x.strip()) for x in args.node_ids.split(",") if x.strip()]
    if not node_ids:
        logger.error("未提供有效节点ID")
        sys.exit(1)

    network = None
    while True:
        try:
            random.seed(time.time())
            power_output_on(args.voltage, args.current)
            random_delay = random.randrange(1, 10000) / 1000.0
            time.sleep(random_delay)
            power_output_off()
            time.sleep(10)
            power_output_on(args.voltage, args.current)
            time.sleep(args.power_on_delay)

            network = canopen.Network()
            bustype = detect_can_bustype(args.interface)
            logger.info(f"连接CAN接口: {args.interface} (类型: {bustype})")
            network.connect(channel=args.interface, bustype=bustype, bitrate=1000000)

            online = wait_for_device_online(network, node_ids, args.eds, args.timeout)
            if online:
                logger.info("测试结果: 所有设备上线成功")
                sys.exit(0)

            logger.error("测试结果: 设备上线失败")
            sys.exit(2)
        except Exception as e:
            logger.error(f"执行失败: {e}")
            sys.exit(3)
        finally:
            if network is not None:
                try:
                    network.disconnect()
                except Exception:
                    pass
            logger.info("脚本结束（保持设备上电状态，不主动断电）")


if __name__ == "__main__":
    main()
