"""
基于 continuous_reading_multidevice_json.py 的单CAN总线版本。

核心改动（最小侵入）：
1. 全局只创建一个 CANopen Network 并连接一次
2. 所有设备线程共享同一个 network
3. 删除每设备内部 new/connect/disconnect network
4. 增加全局 CAN 读取锁，避免并发访问 TPDO
"""

import argparse
import os
import platform
import signal
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import canopen
from loguru import logger

import continuous_reading_multidevice_json as legacy
from shared_test import AllcanDm


# 复用原文件全局状态与函数（UDP、对齐、统计逻辑不改）
device_timestamps = legacy.device_timestamps
device_locks = legacy.device_locks
device_udp_seq_state = legacy.device_udp_seq_state

create_device_logger = legacy.create_device_logger
udp_data_parser_thread = legacy.udp_data_parser_thread
on_can_reading = legacy.on_can_reading
detect_can_bustype = legacy.detect_can_bustype
check_node_online = legacy.check_node_online
load_config = legacy.load_config


# 单CAN总线并发保护锁
can_lock = threading.Lock()
# CAN初始化阶段单独串行锁（避免多个节点同时做SDO初始化）
can_init_lock = threading.Lock()


def handle_sigint(sig, frame):
    print("\n[INFO] 收到 Ctrl+C，安全退出...")
    sys.exit(0)


signal.signal(signal.SIGINT, handle_sigint)


def run_single_device_test(device_config, global_config, network):
    """
    运行单个设备测试（共享全局CAN network）。
    """
    node_id = device_config["node_id"]
    udp_port = device_config["udp_listen_port"]
    can_wait_timeout = global_config.get("can_wait_timeout", 5.0)
    can_init_retries = int(global_config.get("can_init_retries", 3))
    can_init_retry_delay = float(global_config.get("can_init_retry_delay", 0.3))

    log_filename = f"dm_test_node_{node_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    device_logger = create_device_logger(node_id, log_filename)

    device_timestamps[node_id] = {"can": [], "udp": []}
    device_locks[node_id] = threading.Lock()
    device_udp_seq_state[node_id] = {
        "last_seq": None,
        "lost": 0,
        "reordered": 0,
        "duplicate": 0,
        "received": 0,
    }

    try:
        device_logger.info(f"开始设备 {node_id} 测试")
        device_logger.info(f"UDP端口: {udp_port}, IP: {device_config.get('target_ip', 'N/A')}")
        device_logger.info(f"共享CAN网络信息: 接口={global_config['interface']}, 系统={platform.system()}")
        device_logger.info(f"CAN等待超时: {can_wait_timeout}s")

        device_args_dict = {
            "node_id": node_id,
            "eds_filename": global_config["eds_filename"],
            "threshold": device_config.get("threshold", 2350),
            "led": device_config.get("led", 5),
            "exposure": device_config.get("exposure", 250),
            "dm_size_mm": device_config.get("dm_size_mm", 230),
            "dm_size": device_config.get("dm_size", 12),
            "nominal_distance": device_config.get("nominal_distance", 70),
            "broadcast": device_config.get("broadcast", 1),
            "ignore_vl53": device_config.get("ignore_vl53", 1),
            "operation_mode": device_config.get("operation_mode", 3),
            "datamatrix_dense_offset": device_config.get("datamatrix_dense_offset", -10),
            "decode_max_time_ms": device_config.get("decode_max_time_ms", 10000),
            "gain": device_config.get("gain", 10),
            "trans_type": device_config.get("trans_type", 3),
            "target_ip": device_config.get("target_ip", ""),
            "target_udp_port": device_config.get("target_udp_port", udp_port),
        }

        # 关键稳定性策略：初始化阶段串行化 + 重试，避免slcan串口瞬时拥塞导致节点无响应
        dm = None
        with can_init_lock:
            for attempt in range(1, can_init_retries + 1):
                try:
                    device_logger.info(
                        f"初始化ALLCAN-DM设备（共享CAN network）- 尝试 {attempt}/{can_init_retries}"
                    )
                    dm = AllcanDm(network, device_args_dict, bare_minimum=True, force_reset=False)
                    device_logger.info(
                        f"ALLCAN DM设备信息 - 节点: {dm.node_id}, 版本: {dm.version}, 序列号: 0x{dm.serial_number:x}"
                    )
                    device_logger.info("配置设备参数")
                    dm.config_dm(print_config=False)
                    device_logger.info("启动TPDO读取")
                    dm.start_tpdo_readings_no_callback()
                    dm.node.nmt.state = "OPERATIONAL"
                    break
                except Exception as e:
                    if attempt >= can_init_retries:
                        raise
                    device_logger.warning(
                        f"节点初始化失败，将重试: {e}（{attempt}/{can_init_retries}）"
                    )
                    time.sleep(can_init_retry_delay)

        udp_thread = None
        if device_config.get("trans_type", 3) == 3:
            expected_source_ip = device_config.get("target_ip", None)
            bind_ip = device_config.get("bind_ip", "0.0.0.0")
            device_logger.info(
                f"启动UDP数据解析线程，端口: {udp_port}, 绑定IP: {bind_ip}, 期望来源IP: {expected_source_ip or '任意'}"
            )
            udp_thread = threading.Thread(
                target=udp_data_parser_thread,
                args=(node_id, udp_port, device_logger, expected_source_ip, bind_ip),
                daemon=True,
            )
            udp_thread.start()

        count = 0
        valid_count = 0
        fail_count = 0
        decode_time_list = []
        timeout_count = 0

        device_logger.info("开始连续扫码测试...")

        try:
            while True:
                try:
                    # 关键改动：共享CAN总线上的TPDO读取串行化
                    with can_lock:
                        dm.node.tpdo[4].wait_for_reception(timeout=can_wait_timeout)
                        reading = {
                            "status": dm.node.tpdo[1]["Sensor output.Status"].raw,
                            "x_px": dm.node.tpdo[1]["Sensor output.Posx px"].raw,
                            "y_px": dm.node.tpdo[1]["Sensor output.Posy px"].raw,
                            "angle": dm.node.tpdo[1]["Sensor output.Angle fine"].raw / 100,
                            "Capture Timestamp": dm.node.tpdo[3]["Sensor output.Capture Timestamp"].raw,
                            "Computation Time ms": dm.node.tpdo[4]["Sensor output.Computation Time ms"].raw,
                            "Decode complete timestamp": dm.node.tpdo[4]["Sensor output.Decode complete timestamp"].raw,
                            "Age ms": dm.node.tpdo[4]["Sensor output.Age ms"].raw,
                        }

                    on_can_reading(node_id, reading["Decode complete timestamp"], device_logger)

                    count += 1
                    decode_time = reading["Computation Time ms"]
                    if decode_time > 15:
                        timeout_count += 1
                        device_logger.warning(f"扫码超时警告 - 解码时间: {decode_time}ms (超过15ms阈值)")

                    if reading["status"] == 0:
                        valid_count += 1
                        decode_time_list.append(decode_time)
                        total_decode_time = sum(decode_time_list)
                        avg_decode_time = total_decode_time / len(decode_time_list) if decode_time_list else 0
                        max_decode_time = max(decode_time_list) if decode_time_list else 0
                        min_decode_time = min(decode_time_list) if decode_time_list else 0
                        timeout_rate = timeout_count / count * 100 if count > 0 else 0
                        device_logger.info(
                            f"扫码成功 - 扫码平均时间: {avg_decode_time:.2f} ms | "
                            f"扫码最大时间: {max_decode_time:.2f} ms | "
                            f"扫码最小时间: {min_decode_time:.2f} ms | "
                            f"扫码超时次数: {timeout_count} | "
                            f"扫码超时率: {timeout_rate:.2f}%"
                        )
                        if valid_count % 10 == 0:
                            avg_time = sum(decode_time_list[-10:]) / min(10, len(decode_time_list[-10:]))
                            device_logger.info(f"统计信息 - 最近10次平均解码时间: {avg_time:.2f}ms")

                    if reading["status"] != 0:
                        fail_count += 1
                        device_logger.warning(
                            f"扫码失败 - 数据来源: CAN TPDO | "
                            f"状态码: {reading['status']} | "
                            f"解码时间: {decode_time}ms | "
                            f"X坐标(像素): {reading['x_px']}, Y坐标(像素): {reading['y_px']}, "
                            f"角度: {reading['angle']:.2f}°"
                        )

                    total_timeout_rate = timeout_count / count * 100 if count > 0 else 0
                    fail_rate = fail_count / count * 100 if count > 0 else 0
                    device_logger.info(
                        f"扫码统计（数据来源: CAN TPDO） - "
                        f"扫码次数: {count} | "
                        f"扫码成功次数: {valid_count} | "
                        f"扫码失败次数: {fail_count} | "
                        f"扫码成功率: {valid_count/count*100:.2f}% | "
                        f"扫码失败率: {fail_rate:.2f}% | "
                        f"扫码超时率: {total_timeout_rate:.2f}% | "
                        f"解码时间: {reading['Computation Time ms']} ms | "
                        f"捕获时间戳: {reading['Capture Timestamp']} | "
                        f"解码完成时间戳: {reading['Decode complete timestamp']}"
                    )

                    status_desc = "成功" if reading["status"] == 0 else "失败"
                    device_logger.info(
                        f"状态信息 - 状态: {reading['status']} | "
                        f"解码时间: {decode_time} ms | "
                        f"状态说明: {status_desc}"
                    )

                    device_logger.info(
                        f"CAN TPDO数据读取 - 状态码: {reading['status']} ({status_desc}), "
                        f"解码时间: {decode_time}ms, "
                        f"X坐标(像素): {reading['x_px']}, Y坐标(像素): {reading['y_px']}, "
                        f"角度: {reading['angle']:.2f}°, "
                        f"捕获时间戳: {reading['Capture Timestamp']}, "
                        f"解码完成时间戳: {reading['Decode complete timestamp']}, "
                        f"数据年龄: {reading['Age ms']}ms"
                    )

                    if count % 50 == 0:
                        success_rate = valid_count / count * 100 if count > 0 else 0
                        fail_rate = fail_count / count * 100 if count > 0 else 0
                        timeout_rate = timeout_count / count * 100 if count > 0 else 0
                        device_logger.info(
                            f"进度统计（数据来源: CAN TPDO） - "
                            f"总扫码次数: {count}, 成功次数: {valid_count}, 失败次数: {fail_count}, "
                            f"成功率: {success_rate:.1f}%, 失败率: {fail_rate:.1f}%, 超时率: {timeout_rate:.1f}%"
                        )

                except KeyboardInterrupt:
                    device_logger.info("收到中断信号")
                    break
                except Exception as e:
                    # slcan 下高频超时是常见现象，降噪处理避免日志风暴
                    err = str(e).lower()
                    if "timeout" in err or "timed out" in err:
                        continue
                    device_logger.error(f"读取数据错误: {e}")
                    device_logger.debug("{}", traceback.format_exc())
                    time.sleep(0.1)

        except KeyboardInterrupt:
            device_logger.info("测试被用户中断")
        finally:
            device_logger.info("=" * 60)
            device_logger.info("测试完成 - 最终统计（数据来源: CAN TPDO）:")
            device_logger.info(f"总扫码次数: {count}")
            device_logger.info(f"扫码成功次数: {valid_count}")
            device_logger.info(f"扫码失败次数: {fail_count}")

            if count > 0:
                success_rate = valid_count / count * 100
                fail_rate = fail_count / count * 100
                timeout_rate = timeout_count / count * 100
                device_logger.info(f"扫码成功率: {success_rate:.2f}%")
                device_logger.info(f"扫码失败率: {fail_rate:.2f}%")
                device_logger.info(f"扫码超时率: {timeout_rate:.2f}%")

            if decode_time_list:
                device_logger.info(f"平均解码时间: {sum(decode_time_list)/len(decode_time_list):.2f} ms")
                device_logger.info(f"最大解码时间: {max(decode_time_list):.2f} ms")
                device_logger.info(f"最小解码时间: {min(decode_time_list):.2f} ms")

            device_logger.info("=" * 60)
            device_logger.info("时间戳对齐统计（最终统计）:")
            with device_locks[node_id]:
                can_count = len(device_timestamps[node_id]["can"])
                udp_count = len(device_timestamps[node_id]["udp"])
                can_ts_set = {ts for ts, _ in device_timestamps[node_id]["can"]}
                udp_ts_set = {ts for ts, _ in device_timestamps[node_id]["udp"]}
                udp_missing = can_ts_set - udp_ts_set
                can_missing = udp_ts_set - can_ts_set
                device_logger.info(f"  CAN时间戳总数: {can_count}")
                device_logger.info(f"  UDP时间戳总数: {udp_count}")
                device_logger.info(f"  CAN时间戳存在但UDP未对齐: {len(udp_missing)}")
                device_logger.info(f"  UDP时间戳存在但CAN未对齐: {len(can_missing)}")

            device_logger.info("=" * 60)
            device_logger.info("UDP序列号统计（最终统计）:")
            with device_locks[node_id]:
                seq_state = device_udp_seq_state[node_id]
                if seq_state["received"] > 0 or seq_state["lost"] > 0:
                    total_sent = seq_state["received"] + seq_state["lost"]
                    loss_rate = (seq_state["lost"] / total_sent) * 100 if total_sent > 0 else 0
                    reorder_rate = (
                        (seq_state["reordered"] / seq_state["received"]) * 100 if seq_state["received"] > 0 else 0
                    )
                    duplicate_rate = (
                        (seq_state["duplicate"] / seq_state["received"]) * 100 if seq_state["received"] > 0 else 0
                    )
                    device_logger.info(f"  接收包总数: {seq_state['received']}")
                    device_logger.info(f"  丢包数: {seq_state['lost']}")
                    device_logger.info(f"  丢包率: {loss_rate:.2f}% (丢包数/(接收包数+丢包数))")
                    device_logger.info(f"  乱序数: {seq_state['reordered']} (乱序率: {reorder_rate:.2f}%)")
                    device_logger.info(f"  重复/异常数: {seq_state['duplicate']} (重复率: {duplicate_rate:.2f}%)")
                else:
                    device_logger.warning("UDP序列号统计 - 未收到任何UDP数据包，无法进行序列号分析")
            device_logger.info("=" * 60)

        return f"节点 {node_id} 测试完成"

    except Exception as e:
        error_msg = f"设备 {node_id} 测试失败: {str(e)}"
        device_logger.error(error_msg)
        device_logger.error("{}", traceback.format_exc())
        raise Exception(error_msg)


def main():
    default_config_path = os.path.join(os.path.dirname(__file__), "devices_config.json")
    parser = argparse.ArgumentParser(description="多设备ALLcanDM连续扫码（单CAN总线共享版本）")
    parser.add_argument(
        "--config",
        type=str,
        required=False,
        default=default_config_path,
        help="JSON配置文件路径（默认同目录 devices_config.json）",
    )
    parser.add_argument("--to-logfile", action="store_true", help="是否输出日志到文件（每个设备已有独立日志文件）")
    parser.add_argument("--cycle-mode", action="store_true", help="启用循环模式")
    parser.add_argument("--check-interval", type=float, default=0.5, help="循环模式下的节点检测间隔（秒）")
    args = parser.parse_args()

    global_log_filename = f"multidevice_test_single_can_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    logger.remove()

    def format_with_node_id(record):
        node_id = record["extra"].get("node_id", "SYS")
        time_str = record["time"].strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        level = record["level"].name
        name = record["name"]
        function = record["function"]
        line = record["line"]
        message = record["message"]
        return f"{time_str} | {level: <8} | {str(node_id): <2} | {name}:{function}:{line} - {message}\n"

    logger.add(
        global_log_filename,
        level="DEBUG",
        rotation="10 GB",
        retention="100 days",
        compression="zip",
        format=format_with_node_id,
        enqueue=True,
        serialize=False,
        backtrace=True,
        diagnose=True,
    )
    logger.add(sys.stdout, level="INFO", format=format_with_node_id, enqueue=True)

    logger.info(f"全局日志文件: {global_log_filename}")
    logger.info(f"加载配置文件: {args.config}")

    config = load_config(args.config)
    interface = config.get("interface", "/dev/cu.usbmodem112101")
    bustype = detect_can_bustype(interface)
    is_windows_slcan = platform.system().lower() == "windows" and bustype == "slcan"

    global_config = {
        "interface": interface,
        "eds_filename": config.get("eds_filename", "ALLCAN-DATAMATRIX.eds"),
        # Windows + slcan 默认使用更短等待超时，提高多设备公平性，减少锁长期占用
        "can_wait_timeout": config.get("can_wait_timeout", 0.2 if is_windows_slcan else 5.0),
        "can_init_retries": config.get("can_init_retries", 3 if is_windows_slcan else 1),
        "can_init_retry_delay": config.get("can_init_retry_delay", 0.3 if is_windows_slcan else 0.1),
    }
    devices = config.get("devices", [])

    if not devices:
        logger.error("配置文件中没有找到设备配置")
        return

    print("=" * 60)
    print("多设备 ALLcanDM 测试脚本 (单CAN共享架构)")
    print("=" * 60)
    print(f"CAN接口: {global_config['interface']}")
    print(f"EDS文件: {global_config['eds_filename']}")
    print(f"设备数量: {len(devices)}")
    print()

    for i, device in enumerate(devices):
        node_id = device.get("node_id", "N/A")
        target_ip = device.get("target_ip", "N/A")
        udp_port = device.get("udp_listen_port", "N/A")
        print(f"设备 {i+1}: 节点ID={node_id}, IP={target_ip}, UDP端口={udp_port}")
    print()

    # 核心改动：全局只连接一次CAN网络
    network = canopen.Network()
    interface = global_config["interface"]
    bustype = detect_can_bustype(interface)
    logger.info(f"初始化全局CAN网络: {interface} ({bustype})")
    try:
        connect_kwargs = {"channel": interface, "bustype": bustype}
        if bustype == "slcan":
            # slcan 在 Windows 下建议显式设置 bitrate，默认给更稳的 500k
            connect_kwargs["bitrate"] = int(config.get("bitrate", 1000000))
            logger.info(f"slcan连接参数: bitrate={connect_kwargs['bitrate']}")
        network.connect(**connect_kwargs)
    except Exception as e:
        logger.error(f"全局CAN接口连接失败: {e}")
        raise

    try:
        if args.cycle_mode:
            logger.info("启用循环模式：循环检测CAN节点上线")
            logger.info(f"节点检测间隔: {args.check_interval}秒")
            cycle_count = {device["node_id"]: 0 for device in devices}
            device_online_status = {device["node_id"]: False for device in devices}

            while True:
                for device_config in devices:
                    node_id = device_config["node_id"]
                    try:
                        is_online = check_node_online(network, node_id, global_config["eds_filename"], timeout=1.0)
                        if is_online and not device_online_status[node_id]:
                            cycle_count[node_id] += 1
                            device_online_status[node_id] = True
                            logger.info(f"设备 {node_id} 上线检测 - 第 {cycle_count[node_id]} 次供电周期开始")

                            def run_device_test(cfg, cycle_num):
                                try:
                                    logger.info(f"设备 {cfg['node_id']} 开始第 {cycle_num} 次测试")
                                    result = run_single_device_test(cfg, global_config, network)
                                    logger.info(f"设备 {cfg['node_id']} 第 {cycle_num} 次测试完成: {result}")
                                except Exception as ex:
                                    logger.error(f"设备 {cfg['node_id']} 第 {cycle_num} 次测试失败: {ex}")

                            threading.Thread(
                                target=run_device_test,
                                args=(device_config, cycle_count[node_id]),
                                daemon=True,
                            ).start()
                        elif not is_online and device_online_status[node_id]:
                            device_online_status[node_id] = False
                            logger.info(f"设备 {node_id} 下线检测 - 第 {cycle_count[node_id]} 次供电周期结束")
                    except Exception as e:
                        logger.debug(f"检测设备 {node_id} 状态时出错: {e}")
                time.sleep(args.check_interval)
        else:
            print("开始并行启动所有设备...")
            print()
            results = []

            def run_device_wrapper(device_config, shared_network):
                node_id = device_config.get("node_id")
                try:
                    # 避免多设备在同一时刻同时做CAN初始化，降低串口峰值压力
                    startup_delay = float(device_config.get("startup_delay_s", 0.0))
                    if startup_delay > 0:
                        time.sleep(startup_delay)
                    print(f"[并行] 启动设备: 节点 {node_id}")
                    result = run_single_device_test(device_config, global_config, shared_network)
                    return (node_id, result)
                except Exception as e:
                    error_msg = str(e)
                    print(f"[并行] 设备 {node_id} 启动失败: {error_msg}")
                    return (node_id, f"失败: {error_msg}")

            with ThreadPoolExecutor(max_workers=len(devices)) as executor:
                future_to_device = {
                    executor.submit(run_device_wrapper, device_config, network): device_config
                    for device_config in devices
                }
                for future in as_completed(future_to_device):
                    device_config = future_to_device[future]
                    node_id = device_config.get("node_id")
                    try:
                        result = future.result()
                        results.append(result)
                        print(f"[并行] 设备 {node_id} 完成: {result[1]}")
                    except Exception as e:
                        error_msg = str(e)
                        results.append((node_id, f"异常: {error_msg}"))
                        print(f"[并行] 设备 {node_id} 异常: {error_msg}")

            print("\n" + "=" * 60)
            print("测试结果汇总:")
            print("=" * 60)
            for node_id, status in sorted(results, key=lambda x: x[0]):
                print(f"节点 {node_id}: {status}")
            print("\n测试完成。")
    except KeyboardInterrupt:
        logger.info("用户中断测试")
    finally:
        try:
            network.disconnect()
            logger.info("全局CAN接口连接已关闭")
        except Exception:
            pass


if __name__ == "__main__":
    main()

