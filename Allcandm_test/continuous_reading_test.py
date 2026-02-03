import canopen                     # 导入 canopen 库，用于 CANopen 协议通信
import time                        # 导入 time 模块，用于延时和时间相关操作
import argparse                    # 导入 argparse，用于解析命令行参数
import sys                         # 导入 sys，用于系统相关操作
from loguru import logger          # 从 loguru 导入 logger，用于日志输出
from datetime import datetime      # 导入 datetime，用于获取当前时间
from shared_test import AllcanDm, add_dm_shared_arguments, SYNC_TIME  # 导入共享模块中的类和函数
# from power_control_test import power_step_voltage_mode , power_output_off, power_output_on
import threading                   # 导入 threading，用于多线程

udp_timestamps = set()
can_timestamps = set()

lock = threading.Lock()


def parse_udp_payload(data: bytes):
    try:
        text = data.decode(errors="ignore").strip("\x00").strip()
        body = text.strip("()")

        # 同时兼容 ; 和 ,
        if ";" in body:
            fields = body.split(";")
        else:
            fields = body.split(",")

        # 记录原始字段用于调试
        logger.debug(f"原始UDP字段: {fields}")
        
        # 处理空字段，但保留索引对应关系
        # 不要去掉空字段，而是将其转换为默认值
        processed_fields = []
        for f in fields:
            if f == "":
                processed_fields.append("0")  # 空字段设置为0
            else:
                processed_fields.append(f)

        # 检查字段数量
        if len(processed_fields) < 8:
            logger.error(f"字段数量不足: {len(processed_fields)}, 期望至少8个")
            logger.error(f"原始数据: {text}")
            logger.error(f"处理后的字段: {processed_fields}")
            raise ValueError(f"Invalid field count: {len(processed_fields)}")

        # 解析字段
        return {
            "x": float(processed_fields[0]),
            "y": float(processed_fields[1]),
            "angle": float(processed_fields[2]),
            "code": processed_fields[3],  # 可能为空
            "codetime": int(processed_fields[4]),   # 解码时间
            "decode_complete_time": int(processed_fields[5]),   # 解码完成时间
            "sequence_number": int(processed_fields[6]),   # 序列号
            "exposure_timestamp": int(processed_fields[7]),   # 曝光时间戳
            "raw": text,
        }

    except Exception as e:
        logger.error(f"UDP parse error: {data} | {e}")
        return None

def on_can_reading(capture_timestamp):
    with lock:
        can_timestamps.add(capture_timestamp)

        udp_missing = can_timestamps - udp_timestamps
        can_missing = udp_timestamps - can_timestamps

    logger.info(
        # f"CAN ts = {can_timestamps} | upd ts = {udp_timestamps}"
        f"UDP缺失 ={ len(udp_missing)} CAN缺失 = {len(can_missing)}"
    )
  

def uint64_to_string(value, byteorder="big", encoding="ascii"):
    byte_sequence = value.to_bytes(8, byteorder=byteorder)      # 将 uint64 转换为 8 字节的字节序列
    string_value = byte_sequence.decode(encoding, errors="ignore").strip("\x00")  # 解码为字符串并去除空字节
    return string_value                                         # 返回转换后的字符串

def udp_data_parser_thread(dm, udp_port):
    import socket                                               # 在线程内导入 socket 模块

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)     # 创建 UDP socket
    sock.bind(("0.0.0.0", udp_port))                             # 绑定到本机所有网卡和指定端口
    logger.info(f"UDP data parser listening on {udp_port}")     # 打印 UDP 监听端口日志

    while True:                                                  # 无限循环持续接收 UDP 数据
        data, addr = sock.recvfrom(1024)                        # 接收 UDP 数据，最大 1024 字节
        logger.info(f"Received {data} from {addr}") # 打印接收数据长度和来源地址
        parsed = parse_udp_payload(data)
        if not parsed:
            continue

        with lock:
            udp_timestamps.add(parsed["decode_complete_time"])

def main():
    logger.remove()                                                 # 移除 loguru 默认 logger 配置
    # power_output_on(25,5)                                           #开启电源输出 25v ，5A
    parser = argparse.ArgumentParser(                               # 创建命令行参数解析器
        description="DataMatrix continuous reading script."
    )
    add_dm_shared_arguments(parser)                                 # 添加共享的 DM 参数
    parser.add_argument(
        "--to-logfile",                                             # 参数：是否输出日志到文件
        action="store_true",                                        # 出现即为 True
        help="Send log output to a file instead of stdout",
    )

    parser.add_argument(
        "--udp-data-parser",                                        # 参数：是否启用 UDP 数据解析
        type=bool,                                              # 参数类型为 bool
        default=False,                                          # 默认不启用
        help="Use TCP data parser for reading data",
    )

    args = parser.parse_args()                                  # 解析命令行参数
    node_ids = args.node_ids                                      # 获取 CANopen 节点 ID
    eds_filename = args.eds_filename                            # 获取 EDS 文件路径
    interface = args.interface                                  # 获取 CAN 接口名称
    use_udp_data_parser = args.udp_data_parser                  # 是否启用 UDP 解析线程

    if args.to_logfile:                                         # 如果选择日志写文件
        log_filename = (                                        # 生成带时间戳的日志文件名
            f"temperature_test_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        )
        logger.add(
            log_filename,                                      # 日志文件名
            level="INFO",                                      # 日志等级 INFO
            rotation="10 GB",                                  # 单文件最大 10GB
            retention="100 days",                               # 日志保留 100 天
            compression="zip",                                 # 压缩为 zip
            format="{time} - {level} - {message}",             # 日志格式
        )
        print(f"Logging to file: {log_filename}")               # 控制台打印日志文件名
    else:
        logger.add(sys.stdout, level="INFO", format="{time} - {level} - {message}")  # 日志输出到标准输出

    network = canopen.Network()                                 # 创建 CANopen 网络对象
    network.connect(channel=interface, bustype="slcan")         # 连接 SocketCAN 接口
    nodes = {}
    for node_id in node_ids:
        nodes[node_id] = network.add_node(node_id, eds_filename)  # 为每个 node_id 添加节点
        logger.info(f"Added node {node_id}")
             # 添加 CANopen 节点
    dm = AllcanDm(network, args)                                # 创建 AllcanDm 对象
    dm.start_tpdo_readings_no_callback()                        # 启动 TPDO 读取（无回调）

    if use_udp_data_parser:
        print("udp thread created")                                     # 如果启用 UDP 数据解析
        tcp_thread = threading.Thread(                          # 创建线程
            target=udp_data_parser_thread,                      # 线程执行函数
            args=(dm, args.target_udp_port),                    # 线程参数
            daemon=True,                                        # 守护线程
        )
        tcp_thread.start()                                      # 启动线程

    logger.info(                                                 # 打印设备基础信息
        f"ALLCAN DM at node {dm.node_id} / hardware: {dm.version} / version: {dm.version} / S/N: 0x{dm.serial_number:x}"
    )

    config = dm.get_config_dm()                                 # 获取设备配置
    logger.info(                                                 # 打印设备配置参数
        f"ALLCAN-DM config: exposure: {config['exposure']} / LED: {config['led']} / threshold: {config['threshold']} "
        f"/ dm cells: {config['dm_size']} / dm size mm: {config['dm_size_mm']} / nominal distance mm: {config['nominal_distance_mm']}"
    )

    dm.node.nmt.state = "OPERATIONAL"                           # 设置节点为 OPERATIONAL 状态
    count = 0                                                   # 扫码总次数
    vaild_count = 0                                             # 扫码成功次数
    decode_time_list = []                                       # 解码时间列表
    timeout_count = 0                                           # 扫码超时次数

    try:
        while True:                                             # 主循环
            try:
                dm.node.tpdo[4].wait_for_reception()            # 等待 TPDO4 接收
                reading = {}                                    # 创建数据字典

                reading["status"] = dm.node.tpdo[1]["Sensor output.Status"].raw
                # reading["label_0-7"] = dm.node.tpdo[2]["Sensor output.Encoded string 0-7"].raw
                # reading["label_8-15"] = dm.node.tpdo[3]["Sensor output.Encoded string 8-15"].raw
                reading["x_px"] = dm.node.tpdo[1]["Sensor output.Posx px"].raw
                reading["y_px"] = dm.node.tpdo[1]["Sensor output.Posy px"].raw
                # reading["x_mm"] = dm.node.tpdo[4]["Sensor output.Posx mm x10"].raw / 10
                # reading["y_mm"] = dm.node.tpdo[4]["Sensor output.Posy mm x10"].raw / 10
                # reading["distance_mm"] = dm.node.tpdo[4]["Sensor output.Distance mm"].raw
                reading["angle"] = dm.node.tpdo[1]["Sensor output.Angle fine"].raw / 100

                reading["Capture Timestamp"] = dm.node.tpdo[3]["Sensor output.Capture Timestamp"].raw   #捕获时间戳

                reading["Computation Time ms"] = dm.node.tpdo[4]["Sensor output.Computation Time ms"].raw
                reading["Decode complete timestamp"] = dm.node.tpdo[4]["Sensor output.Decode complete timestamp"].raw   #解码完成时间戳
                reading["Age ms"] = dm.node.tpdo[4]["Sensor output.Age ms"].raw

                
                # label_0_7_str = uint64_to_string(reading["label_0-7"])[::-1]  # 解码前 8 字节字符串并反转
                # label_8_15_str = uint64_to_string(reading["label_8-15"])[::-1]# 解码后 8 字节字符串并反转
                # reading["label"] = f"{label_0_7_str}{label_8_15_str}"          # 拼接完整标签

                on_can_reading(
                    reading["Decode complete timestamp"]
                )
                logger.debug(
                    f"upd timestamp {(udp_timestamps)}"
                    f"can timestamp {(can_timestamps)}"
                )
                
                count += 1
                
                # 获取解码时间
                decode_time = reading["Computation Time ms"]
                
                # 判断是否扫码超时（大于15ms）
                if decode_time > 15:
                    timeout_count += 1
                    logger.warning(f"扫码超时！解码时间: {decode_time}ms")
                
                if reading["status"] == 0:                     
                    vaild_count += 1       
                    print("扫码成功")               
                    decode_time_list.append(decode_time)  # 记录解码时间
                    
                    # 统计信息计算
                    total_decode_time = sum(decode_time_list)
                    avg_decode_time = total_decode_time / len(decode_time_list) if decode_time_list else 0
                    max_decode_time = max(decode_time_list) if decode_time_list else 0
                    min_decode_time = min(decode_time_list) if decode_time_list else 0
                    
                    # 计算超时率
                    timeout_rate = timeout_count / count * 100 if count > 0 else 0
                    
                    logger.info(
                        f"扫码平均时间: {avg_decode_time:.2f} ms | "
                        f"扫码最大时间: {max_decode_time:.2f} ms | "
                        f"扫码最小时间: {min_decode_time:.2f} ms | "
                        f"扫码超时次数: {timeout_count} | "
                        f"扫码超时率: {timeout_rate:.2f}%"
                    )
                
                # 计算总体统计信息
                total_timeout_rate = timeout_count / count * 100 if count > 0 else 0
                
                logger.info(
                    f"扫码次数: {count} | "
                    f"扫码成功次数: {vaild_count} | "
                    f"扫码成功率: {vaild_count/count*100:.2f}% | "
                    f"扫码超时率: {total_timeout_rate:.2f}%"
                    f"解码时间: {reading['Computation Time ms']} \n"
                    f"捕获时间戳: {reading['Capture Timestamp']} | "
                    f"解码完成时间戳: {reading['Decode complete timestamp']}"
                )

                logger.info(
                    f"状态: {reading['status']} | "
                    f"解码时间: {decode_time} ms | "
                    f"状态说明: {'成功' if reading['status'] == 0 else '失败'}"
                )
                
            except KeyboardInterrupt:                           
                break
            except Exception as e:                               
                logger.error(f"Error reading data: {e}")         
            time.sleep(0.01)                                     # 主循环延时，防止 CPU 占满
    except KeyboardInterrupt:
        pass
    finally:
        # 最终统计信息
        logger.info("=" * 50)
        logger.info("扫码测试最终统计:")
        logger.info(f"总扫码次数: {count}")
        logger.info(f"扫码成功次数: {vaild_count}")
        logger.info(f"扫码成功率: {vaild_count/count*100:.2f}%" if count > 0 else "扫码成功率: 0%")
        logger.info(f"扫码超时次数: {timeout_count}")
        logger.info(f"扫码超时率: {timeout_count/count*100:.2f}%" if count > 0 else "扫码超时率: 0%")
        
        if decode_time_list:
            logger.info(f"平均解码时间: {sum(decode_time_list)/len(decode_time_list):.2f} ms")
            logger.info(f"最大解码时间: {max(decode_time_list):.2f} ms")
            logger.info(f"最小解码时间: {min(decode_time_list):.2f} ms")
        
        logger.info("=" * 50)
        
        network.disconnect()                                    # 断开 CANopen 网络
        logger.info("End")                                      


if __name__ == "__main__":
    main()                                                      # 程序入口