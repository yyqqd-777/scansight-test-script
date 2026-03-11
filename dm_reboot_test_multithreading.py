"""
上电 + 多CAN总线等待设备上线测试脚本（多线程版本）

结构：

主线程
│
├── 控制电源
│
├── 线程1 → CAN总线1（COM6）
├── 线程2 → CAN总线2（COM8）
├── 线程3 → CAN总线3（COM9）
└── 线程4 → CAN总线4（COM10）
"""

import argparse
import logging
import platform
import signal
import sys
import time
import threading
import random

import canopen
from Allcandm_test.set_power_parameters import set_voltage_current


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)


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
    system = platform.system().lower()

    if system == "linux":
        if interface.startswith("can") and interface[3:].isdigit():
            return "socketcan"
        if interface.startswith("/dev/"):
            return "slcan"
        return "socketcan"

    return "slcan"


# ================= 电源控制 =================

def power_output_on(voltage, current):
    set_voltage_current(
        port=POWER_CONFIG["port"],
        baudrate=POWER_CONFIG["baudrate"],
        slave_address=POWER_CONFIG["slave_address"],
        voltage=voltage,
        current=current,
        power_on=True,
    )
    logger.info(f"[电源] 上电 - {voltage}V / {current}A")


def power_output_off():
    set_voltage_current(
        port=POWER_CONFIG["port"],
        baudrate=POWER_CONFIG["baudrate"],
        slave_address=POWER_CONFIG["slave_address"],
        voltage=0.0,
        current=0.0,
        power_on=False
    )
    logger.info("[电源] 断电完成")


# ================= 等待设备上线 =================

def wait_for_device_online(network, node_ids, eds_filename, timeout=120):

    logger.info(f"[{network.bus.channel_info}] 等待设备上线: {node_ids}")

    start_time = time.time()
    online_nodes = set()

    for node_id in node_ids:
        try:
            network.add_node(node_id, eds_filename)
            time.sleep(0.3)
        except Exception as e:
            logger.warning(f"添加节点 {node_id} 失败: {e}")

    while time.time() - start_time < timeout:

        for node_id in node_ids:

            if node_id in online_nodes:
                continue

            try:
                node = network[node_id]
                state = node.nmt.state

                if state in ["OPERATIONAL", "PRE-OPERATIONAL", "STOPPED"]:
                    online_nodes.add(node_id)
                    logger.info(f"[节点{node_id}] 已上线 - 状态: {state}")

            except Exception:
                pass

        if len(online_nodes) == len(node_ids):
            logger.info(f"全部节点上线成功: {list(online_nodes)}")
            return True

        time.sleep(0.5)

    logger.warning(f"上线超时，未上线: {[x for x in node_ids if x not in online_nodes]}")
    return False


# ================= 单条CAN总线测试线程 =================

def run_can_test(interface, node_ids, eds, timeout, result_dict, key):

    network = None

    try:

        network = canopen.Network()

        bustype = detect_can_bustype(interface)

        logger.info(f"[{interface}] 连接CAN接口")

        network.connect(
            channel=interface,
            bustype=bustype,
            bitrate=1000000
        )

        online = wait_for_device_online(network, node_ids, eds, timeout)

        result_dict[key] = online

    except Exception as e:

        logger.error(f"[{interface}] 执行异常: {e}")

        result_dict[key] = False

    finally:

        if network:

            try:
                network.disconnect()
            except Exception:
                pass

        logger.info(f"[{interface}] 测试结束")


# ================= 主函数 =================

def main():

    signal.signal(signal.SIGINT, safe_exit)
    signal.signal(signal.SIGTERM, safe_exit)

    parser = argparse.ArgumentParser(description="多CAN上电上线测试")

    parser.add_argument("--eds", type=str, default="ALLCAN-DATAMATRIX.eds")
    parser.add_argument("--timeout", type=int, default=POWER_CONFIG["device_online_timeout"])
    parser.add_argument("--voltage", type=float, default=POWER_CONFIG["voltage"])
    parser.add_argument("--current", type=float, default=POWER_CONFIG["current"])
    parser.add_argument("--power-on-delay", type=int, default=POWER_CONFIG["power_on_delay"])

    args = parser.parse_args()

    count = 0
    power_is_on = False

    try:

        while True:

            random.seed(time.time())

            # ========= 电源流程 =========

            power_output_off()
            power_is_on = False
            time.sleep(5)

            power_output_on(args.voltage, args.current)
            power_is_on = True

            random_delay = random.uniform(1, 10)

            logger.info(f"随机掉电延时: {random_delay:.2f} 秒")

            time.sleep(random_delay)

            power_output_off()
            power_is_on = False

            time.sleep(5)

            power_output_on(args.voltage, args.current)
            power_is_on = True

            time.sleep(args.power_on_delay)

            # ========= 启动多CAN线程 =========

            results = {}

            t1 = threading.Thread(
                target=run_can_test,
                args=("COM6", [1], args.eds, args.timeout, results, "can1")
            )

            t2 = threading.Thread(
                target=run_can_test,
                args=("COM8", [5], args.eds, args.timeout, results, "can2")
            )

            t3 = threading.Thread(
                target=run_can_test,
                args=("COM5", [7], args.eds, args.timeout, results, "can3")
            )

            t4 = threading.Thread(
                target=run_can_test,
                args=("COM7", [6], args.eds, args.timeout, results, "can4")
            )

            threads = [t1, t2, t3, t4]

            for t in threads:
                t.start()

            for t in threads:
                t.join()

            count += 1

            # ========= 结果判断 =========

            if all(results.get(k) for k in ["can1", "can2", "can3", "can4"]):

                logger.info(f"✅ 四条CAN全部上线成功，第 {count} 次")

            else:

                raise RuntimeError("存在CAN总线上线失败")

    except Exception as e:

        logger.error(f"主流程异常: {e}")

    finally:

        if not power_is_on:

            try:

                logger.warning("检测到电源未处于上电状态，尝试恢复上电...")

                power_output_on(args.voltage, args.current)

                logger.info("电源恢复成功，当前保持输出状态")

            except Exception as e:

                logger.critical(f"电源恢复失败！！！需要人工检查: {e}")

        logger.info("程序结束，保持电源输出状态")

        sys.exit(1)


if __name__ == "__main__":
    main()