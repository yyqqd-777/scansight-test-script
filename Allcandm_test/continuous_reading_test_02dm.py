"""
ALLcanDM 单设备连续扫码测试脚本（节点2专用版本）

本脚本用于对单个ALLcanDM设备进行连续扫码测试，支持：
- CAN总线数据接收和处理
- UDP网络数据接收和解析
- CAN和UDP时间戳实时比对
- 扫码成功率、解码时间等统计
- 超时检测和报告

适用于节点ID为2的设备测试。
"""

import canopen                     # 导入 canopen 库，用于 CANopen 协议通信
import time                        # 导入 time 模块，用于延时和时间相关操作
import argparse                    # 导入 argparse，用于解析命令行参数
import sys                         # 导入 sys，用于系统相关操作
from loguru import logger          # 从 loguru 导入 logger，用于日志输出
from datetime import datetime      # 导入 datetime，用于获取当前时间
from shared_test import AllcanDm, add_dm_shared_arguments, SYNC_TIME  # 导入共享模块中的类和函数
from power_control_test import power_step_voltage_mode , power_output_off, power_output_on
import threading                   # 导入 threading，用于多线程

# ============================================================================
# 全局变量：时间戳集合和线程锁
# ============================================================================
udp_timestamps = set()            # UDP数据的时间戳集合（用于比对）
can_timestamps = set()             # CAN数据的时间戳集合（用于比对）
lock = threading.Lock()            # 线程锁，用于保护时间戳集合的并发访问


def parse_udp_payload(data: bytes):
    """
    解析UDP数据包
    
    从ALLcanDM设备通过UDP发送的数据包格式：
    格式1: (x;y;angle;code;codetime;decode_complete_time;sequence_number;exposure_timestamp)
    格式2: (x,y,angle,code,codetime,decode_complete_time,sequence_number,exposure_timestamp)
    
    参数:
        data (bytes): UDP接收到的原始字节数据
        
    返回:
        dict: 解析后的数据字典，包含以下字段：
            - x (float): X位置（像素或毫米）
            - y (float): Y位置（像素或毫米）
            - angle (float): 角度（度）
            - code (str): 编码字符串（数据矩阵内容，可能为空）
            - codetime (int): 解码时间（毫秒）
            - decode_complete_time (int): 解码完成时间戳（微秒）
            - sequence_number (int): 序列号
            - exposure_timestamp (int): 曝光时间戳（微秒）
            - raw (str): 原始数据字符串（用于调试）
        
        如果解析失败，返回 None
    """
    try:
        # 将字节数据解码为字符串，忽略解码错误，去除空字符和首尾空白
        text = data.decode(errors="ignore").strip("\x00").strip()
        # 去除数据包两端的括号
        body = text.strip("()")

        # 同时兼容分号(;)和逗号(,)分隔符
        # 设备可能使用不同的分隔符格式
        if ";" in body:
            fields = body.split(";")
        else:
            fields = body.split(",")

        # 记录原始字段用于调试（仅在DEBUG级别）
        logger.debug(f"原始UDP字段: {fields}")
        
        # 处理空字段，但保留索引对应关系
        # 不要去掉空字段，而是将其转换为默认值0，确保字段索引一致
        processed_fields = []
        for f in fields:
            if f == "":
                processed_fields.append("0")  # 空字段设置为0
            else:
                processed_fields.append(f)

        # 检查字段数量（至少需要8个字段）
        if len(processed_fields) < 8:
            logger.error(f"字段数量不足: {len(processed_fields)}, 期望至少8个")
            logger.error(f"原始数据: {text}")
            logger.error(f"处理后的字段: {processed_fields}")
            raise ValueError(f"Invalid field count: {len(processed_fields)}")

        # 解析各个字段并转换为相应的数据类型
        return {
            "x": float(processed_fields[0]),                      # X位置（浮点数）
            "y": float(processed_fields[1]),                      # Y位置（浮点数）
            "angle": float(processed_fields[2]),                   # 角度（浮点数，度）
            "code": processed_fields[3],                          # 编码字符串（可能为空）
            "codetime": int(processed_fields[4]),                 # 解码时间（整数，毫秒）
            "decode_complete_time": int(processed_fields[5]),     # 解码完成时间戳（整数，微秒）
            "sequence_number": int(processed_fields[6]),         # 序列号（整数）
            "exposure_timestamp": int(processed_fields[7]),       # 曝光时间戳（整数，微秒）
            "raw": text,                                          # 原始数据字符串（用于调试）
        }

    except Exception as e:
        # 解析失败时记录错误并返回None
        logger.error(f"UDP parse error: {data} | {e}")
        return None

def on_can_reading(capture_timestamp):
    """
    CAN数据接收回调函数，用于时间戳比对
    
    当从CAN总线接收到数据时调用此函数，记录时间戳并与UDP时间戳进行比对。
    通过比对可以检测数据丢失情况：
    - UDP缺失：CAN收到了但UDP没收到（网络丢包）
    - CAN缺失：UDP收到了但CAN没收到（CAN总线问题）
    
    参数:
        capture_timestamp (int): CAN数据中的解码完成时间戳（微秒）
    """
    # 使用线程锁保护时间戳集合的并发访问
    with lock:
        # 将CAN时间戳添加到集合中
        can_timestamps.add(capture_timestamp)

        # 计算时间戳差异：
        # UDP缺失 = CAN有但UDP没有的时间戳（网络丢包）
        udp_missing = can_timestamps - udp_timestamps
        # CAN缺失 = UDP有但CAN没有的时间戳（CAN总线问题）
        can_missing = udp_timestamps - can_timestamps

    # 输出比对结果（简化输出，不显示完整时间戳集合）
    logger.info(
        # 详细模式（已注释）：显示完整的时间戳集合
        # f"CAN ts = {can_timestamps} | upd ts = {udp_timestamps} \n"
        f"UDP缺失 ={ len(udp_missing)} CAN缺失 = {len(can_missing)}"
    )
  

def uint64_to_string(value, byteorder="big", encoding="ascii"):
    """
    将64位无符号整数转换为字符串
    
    用于将CANopen对象字典中存储的字符串数据（通常以uint64格式存储）
    转换回可读的字符串格式。常用于解析数据矩阵编码字符串。
    
    参数:
        value (int): 64位无符号整数值
        byteorder (str): 字节序，"big"（大端）或 "little"（小端），默认 "big"
        encoding (str): 字符编码，默认 "ascii"
        
    返回:
        str: 解码后的字符串（去除空字符）
    """
    # 将整数转换为8字节的字节序列
    byte_sequence = value.to_bytes(8, byteorder=byteorder)
    # 解码为字符串，忽略解码错误，去除空字节
    string_value = byte_sequence.decode(encoding, errors="ignore").strip("\x00")
    return string_value

def udp_data_parser_thread(dm, udp_port):
    """
    UDP数据解析线程函数
    
    在独立线程中运行，持续监听UDP端口，接收设备发送的数据包。
    解析数据包并提取时间戳，用于与CAN数据进行比对。
    
    参数:
        dm: AllcanDm对象（当前未使用，保留用于未来扩展）
        udp_port (int): UDP监听端口号
        
    注意:
        此函数在独立线程中运行，使用守护线程模式（daemon=True），
        主程序退出时自动终止。
    """
    import socket                                               # 在线程内导入 socket 模块

    # 创建UDP socket（数据报套接字）
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    # 绑定到本机所有网卡（0.0.0.0）和指定端口
    # 0.0.0.0 表示监听所有网络接口
    sock.bind(("0.0.0.0", udp_port))
    logger.info(f"UDP data parser listening on {udp_port}")

    # 无限循环持续接收UDP数据
    while True:
        # 接收UDP数据包，最大1024字节
        # 返回数据内容和发送方地址
        data, addr = sock.recvfrom(1024)
        logger.info(f"Received {data} from {addr}")
        
        # 解析UDP数据包
        parsed = parse_udp_payload(data)
        if not parsed:
            # 解析失败，跳过本次数据
            continue

        # 使用线程锁保护时间戳集合
        with lock:
            # 将UDP数据中的解码完成时间戳添加到集合中
            udp_timestamps.add(parsed["decode_complete_time"])

def main():
    """
    主函数：单设备连续扫码测试
    
    主要流程：
    1. 解析命令行参数
    2. 配置日志系统
    3. 连接CAN总线并初始化设备
    4. 启动UDP数据解析线程（可选）
    5. 进入主循环，持续接收和处理扫码数据
    6. 统计扫码成功率、解码时间等信息
    7. 进行CAN和UDP时间戳比对
    """
    # 移除loguru默认logger配置，准备重新配置
    logger.remove()
    
    # 电源控制（已注释，需要时可启用）
    # power_output_on(25, 5)  # 开启电源输出 25V，5A
    
    # 创建命令行参数解析器
    parser = argparse.ArgumentParser(
        description="DataMatrix continuous reading script."
    )
    
    # 添加共享的DM参数（从shared_test模块导入）
    # 包括：interface, node_id, eds_filename, threshold, led, exposure等
    add_dm_shared_arguments(parser)
    
    # 添加日志文件输出选项
    parser.add_argument(
        "--to-logfile",                                             # 参数名
        action="store_true",                                        # 出现即为True，不出现为False
        help="Send log output to a file instead of stdout",         # 帮助信息
    )

    # 添加UDP数据解析器选项
    parser.add_argument(
        "--udp-data-parser",                                        # 参数名
        type=bool,                                                  # 参数类型为bool
        default=False,                                              # 默认不启用
        help="Use UDP data parser for reading data",               # 帮助信息（注意：帮助信息写的是TCP，实际是UDP）
    )

    # 解析命令行参数
    args = parser.parse_args()
    
    # 提取关键参数
    node_id = args.node_id                                      # CANopen节点ID
    eds_filename = args.eds_filename                            # EDS文件路径（设备描述文件）
    interface = args.interface                                  # CAN接口名称（如/dev/cu.usbmodem112101）
    use_udp_data_parser = args.udp_data_parser                  # 是否启用UDP解析线程

    # 配置日志系统
    if args.to_logfile:
        # 如果选择日志写文件，生成带时间戳的日志文件名
        log_filename = (
            f"temperature_test_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        )
        logger.add(
            log_filename,                                      # 日志文件名
            level="INFO",                                      # 日志等级：INFO（包含INFO、WARNING、ERROR）
            rotation="10 GB",                                  # 单文件最大10GB时自动轮转
            retention="100 days",                              # 日志保留100天，过期自动删除
            compression="zip",                                 # 轮转后的日志文件压缩为zip格式
            format="{time} - {level} - {message}",             # 日志格式：时间 - 级别 - 消息
        )
        print(f"Logging to file: {log_filename}")               # 控制台打印日志文件名
    else:
        # 否则日志输出到标准输出（控制台）
        logger.add(
            sys.stdout, 
            level="INFO", 
            format="{time} - {level} - {message}"
        )

    # ========================================================================
    # 初始化CANopen网络和设备
    # ========================================================================
    
    # 创建CANopen网络对象
    network = canopen.Network()
    # 连接CAN接口（使用slcan类型，适用于USB转CAN适配器）
    network.connect(channel=interface, bustype="slcan")
    # 添加CANopen节点到网络（使用EDS文件描述设备）
    node = network.add_node(node_id, eds_filename)
    # 创建AllcanDm对象（封装了设备操作）
    dm = AllcanDm(network, args)
    # 启动TPDO读取（无回调模式，需要手动读取数据）
    # 无回调模式适合需要精确控制数据读取时机的场景
    dm.start_tpdo_readings_no_callback()

    # ========================================================================
    # 启动UDP数据解析线程（如果启用）
    # ========================================================================
    
    if use_udp_data_parser:
        print("udp thread created")
        # 创建UDP数据解析线程
        # 注意：变量名是tcp_thread，但实际是UDP线程（可能是历史遗留）
        udp_thread = threading.Thread(
            target=udp_data_parser_thread,                      # 线程执行函数
            args=(dm, args.target_udp_port),                    # 线程参数：设备对象和UDP端口
            daemon=True,                                         # 守护线程：主程序退出时自动终止
        )
        udp_thread.start()                                       # 启动线程

    # ========================================================================
    # 打印设备信息
    # ========================================================================
    
    logger.info(
        f"ALLCAN DM at node {dm.node_id} / hardware: {dm.version} / version: {dm.version} / S/N: 0x{dm.serial_number:x}"
    )

    # 获取并打印设备当前配置参数
    config = dm.get_config_dm()
    logger.info(
        f"ALLCAN-DM config: exposure: {config['exposure']} / LED: {config['led']} / threshold: {config['threshold']} "
        f"/ dm cells: {config['dm_size']} / dm size mm: {config['dm_size_mm']} / nominal distance mm: {config['nominal_distance_mm']}"
    )

    # ========================================================================
    # 设置设备为操作状态，初始化统计变量
    # ========================================================================
    
    # 设置节点为OPERATIONAL状态（使设备开始工作）
    dm.node.nmt.state = "OPERATIONAL"
    
    # 初始化统计变量
    count = 0                                                   # 扫码总次数（包括成功和失败）
    vaild_count = 0                                             # 扫码成功次数（status=0）
    decode_time_list = []                                       # 解码时间列表（仅记录成功的）
    timeout_count = 0                                           # 扫码超时次数（解码时间>15ms）

    # ========================================================================
    # 主循环：持续接收和处理扫码数据
    # ========================================================================
    
    try:
        while True:                                             # 无限循环，直到用户中断（Ctrl+C）
            try:
                # 等待TPDO4数据接收（TPDO4包含解码完成时间戳）
                # 这是一个阻塞调用，直到收到数据或超时
                dm.node.tpdo[4].wait_for_reception()
                
                # 创建数据字典，存储本次扫码的所有信息
                reading = {}

                # ============================================================
                # 从TPDO1读取：状态、位置、角度
                # ============================================================
                reading["status"] = dm.node.tpdo[1]["Sensor output.Status"].raw
                # 状态值说明：0=成功，非0=失败（具体错误码见设备文档）
                
                # 编码字符串（已注释，当前版本不需要）
                # reading["label_0-7"] = dm.node.tpdo[2]["Sensor output.Encoded string 0-7"].raw
                # reading["label_8-15"] = dm.node.tpdo[3]["Sensor output.Encoded string 8-15"].raw
                
                # 位置信息（像素单位）
                reading["x_px"] = dm.node.tpdo[1]["Sensor output.Posx px"].raw
                reading["y_px"] = dm.node.tpdo[1]["Sensor output.Posy px"].raw
                
                # 位置信息（毫米单位，已注释）
                # reading["x_mm"] = dm.node.tpdo[4]["Sensor output.Posx mm x10"].raw / 10
                # reading["y_mm"] = dm.node.tpdo[4]["Sensor output.Posy mm x10"].raw / 10
                # reading["distance_mm"] = dm.node.tpdo[4]["Sensor output.Distance mm"].raw
                
                # 角度（从0.01度单位转换为度）
                reading["angle"] = dm.node.tpdo[1]["Sensor output.Angle fine"].raw / 100

                # ============================================================
                # 从TPDO3读取：捕获时间戳
                # ============================================================
                reading["Capture Timestamp"] = dm.node.tpdo[3]["Sensor output.Capture Timestamp"].raw
                # 捕获时间戳：图像捕获时的设备内部时间戳（微秒）

                # ============================================================
                # 从TPDO4读取：解码时间和完成时间戳
                # ============================================================
                reading["Computation Time ms"] = dm.node.tpdo[4]["Sensor output.Computation Time ms"].raw
                # 计算时间：解码算法执行时间（毫秒）
                
                reading["Decode complete timestamp"] = dm.node.tpdo[4]["Sensor output.Decode complete timestamp"].raw
                # 解码完成时间戳：解码完成时的设备内部时间戳（微秒）
                
                reading["Age ms"] = dm.node.tpdo[4]["Sensor output.Age ms"].raw
                # 数据年龄：从捕获到当前的时间差（毫秒）

                
                # ============================================================
                # 编码字符串处理（已注释，当前版本不需要）
                # ============================================================
                # label_0_7_str = uint64_to_string(reading["label_0-7"])[::-1]  # 解码前8字节字符串并反转
                # label_8_15_str = uint64_to_string(reading["label_8-15"])[::-1]# 解码后8字节字符串并反转
                # reading["label"] = f"{label_0_7_str}{label_8_15_str}"          # 拼接完整标签

                # ============================================================
                # CAN数据时间戳比对
                # ============================================================
                # 调用回调函数，记录CAN时间戳并与UDP时间戳比对
                on_can_reading(
                    reading["Decode complete timestamp"]
                )
                # 详细调试信息（已注释，需要时可启用）
                # logger.debug(
                #     f"upd timestamp {(udp_timestamps)}"
                #     f"can timestamp {(can_timestamps)}"
                # )
                
                # 更新统计计数
                count += 1
                
                # 获取解码时间（用于超时检测）
                decode_time = reading["Computation Time ms"]
                
                # 判断是否扫码超时（解码时间大于15ms视为超时）
                if decode_time > 15:
                    timeout_count += 1
                    logger.warning(f"扫码超时！解码时间: {decode_time}ms")
                
                # ============================================================
                # 处理扫码成功的情况（status=0表示成功）
                # ============================================================
                if reading["status"] == 0:
                    # 更新成功计数
                    vaild_count += 1
                    print("扫码成功")
                    # 记录解码时间（仅记录成功的，用于统计）
                    decode_time_list.append(decode_time)
                    
                    # 计算统计信息
                    total_decode_time = sum(decode_time_list)
                    # 平均解码时间
                    avg_decode_time = total_decode_time / len(decode_time_list) if decode_time_list else 0
                    # 最大解码时间
                    max_decode_time = max(decode_time_list) if decode_time_list else 0
                    # 最小解码时间
                    min_decode_time = min(decode_time_list) if decode_time_list else 0
                    
                    # 计算超时率（超时次数/总次数）
                    timeout_rate = timeout_count / count * 100 if count > 0 else 0
                    
                    # 输出统计信息（每次成功扫码都输出）
                    logger.info(
                        f"扫码平均时间: {avg_decode_time:.2f} ms | "
                        f"扫码最大时间: {max_decode_time:.2f} ms | "
                        f"扫码最小时间: {min_decode_time:.2f} ms | "
                        f"扫码超时次数: {timeout_count} | "
                        f"扫码超时率: {timeout_rate:.2f}%"
                    )
                
                # ============================================================
                # 输出每次扫码的详细信息（无论成功或失败）
                # ============================================================
                
                # 计算总体统计信息
                total_timeout_rate = timeout_count / count * 100 if count > 0 else 0
                
                # 输出总体统计和本次扫码信息
                logger.info(
                    f"扫码次数: {count} | "
                    f"扫码成功次数: {vaild_count} | "
                    f"扫码成功率: {vaild_count/count*100:.2f}% | "
                    f"扫码超时率: {total_timeout_rate:.2f}% | "
                    f"解码时间: {reading['Computation Time ms']} ms | "
                    f"捕获时间戳: {reading['Capture Timestamp']} | "
                    f"解码完成时间戳: {reading['Decode complete timestamp']}"
                )

                # 输出状态信息（简化版）
                logger.info(
                    f"状态: {reading['status']} | "
                    f"解码时间: {decode_time} ms | "
                    f"状态说明: {'成功' if reading['status'] == 0 else '失败'}"
                )
                
            except KeyboardInterrupt:
                # 用户中断（Ctrl+C），退出循环
                break
            except Exception as e:
                # 其他异常，记录错误但继续运行
                logger.error(f"Error reading data: {e}")
            # 主循环延时，防止CPU占满（10ms延时）
            time.sleep(0.01)
            
    except KeyboardInterrupt:
        # 外层异常处理，捕获用户中断
        pass
    finally:
        # ====================================================================
        # 清理和最终统计
        # ====================================================================
        
        # 输出最终统计信息
        logger.info("=" * 50)
        logger.info("扫码测试最终统计:")
        logger.info(f"总扫码次数: {count}")
        logger.info(f"扫码成功次数: {vaild_count}")
        logger.info(f"扫码成功率: {vaild_count/count*100:.2f}%" if count > 0 else "扫码成功率: 0%")
        logger.info(f"扫码超时次数: {timeout_count}")
        logger.info(f"扫码超时率: {timeout_count/count*100:.2f}%" if count > 0 else "扫码超时率: 0%")
        
        # 解码时间统计（仅统计成功的扫码）
        if decode_time_list:
            logger.info(f"平均解码时间: {sum(decode_time_list)/len(decode_time_list):.2f} ms")
            logger.info(f"最大解码时间: {max(decode_time_list):.2f} ms")
            logger.info(f"最小解码时间: {min(decode_time_list):.2f} ms")
        
        logger.info("=" * 50)
        
        # 断开CANopen网络连接
        network.disconnect()
        logger.info("End")                                      


if __name__ == "__main__":
    """
    程序入口点
    
    当脚本直接运行时（而非被导入），执行main()函数。
    """
    main()