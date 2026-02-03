"""
基于JSON配置的多设备ALLcanDM连续扫码测试脚本（带电源控制循环）

支持同时测试多个ALLcanDM设备，每个设备独立处理CAN和UDP数据，
并进行时间戳比对分析。

支持平台：
- macOS: 使用 slcan 类型（USB转CAN适配器，如 /dev/cu.usbmodem112101）
- Linux: 使用 socketcan 类型（原生CAN接口，如 can0, can1）

电源控制流程：
- 上电 → 等待5秒 → 执行扫码测试（60秒）
- 如果上电后90秒内没有收到CAN ID和UDP数据，保持上电并结束程序
- 如果有数据，正常输出结果，60秒后断电
- 断电后等待5秒，再上电，循环
- 循环次数可控（无限循环或固定次数）
"""

import canopen
import time
import json
import argparse
import sys
import signal
import os
import platform
import threading
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from loguru import logger
from datetime import datetime
from set_power_parameters import set_voltage_current
from shared_test import AllcanDm, SYNC_TIME
import traceback

# 电源控制参数配置
POWER_CONFIG = {
    'port': 'COM3',        # 串口名称（可根据实际情况修改）
    'baudrate': 9600,       # 波特率
    'slave_address': 1,     # 从站地址
    'voltage': 24.0,        # 测试电压（V）
    'current': 1.0,         # 测试电流（A）
    'power_on_delay': 5,    # 上电后等待时间（秒）
    'power_off_delay': 5,   # 断电后等待时间（秒）
    'test_duration': 60,    # 单次测试持续时间（秒）
    'data_check_timeout': 90,  # 数据检测超时时间（秒），上电后90秒内必须收到数据
}

# 为每个设备维护独立的时间戳缓存（带时间窗口对齐）
# 结构: {node_id: {"can": [(timestamp, arrival_time), ...], "udp": [(timestamp, arrival_time), ...]}}
device_timestamps = {}
device_locks = {}  # {node_id: threading.Lock()}

# 时间窗口对齐参数（毫秒）
ALIGN_WINDOW_MS = 30  # CAN和UDP时间戳匹配的时间窗口（滑动窗口），默认30ms
TS_MATCH_TOLERANCE = 30  # 时间戳值匹配容差（毫秒），默认30ms

# 为每个设备维护UDP序列号状态（用于丢包统计）
device_udp_seq_state = {}  # {node_id: {"last_seq": None, "lost": 0, "reordered": 0, "duplicate": 0, "received": 0}}

# 为每个设备维护数据接收标志（用于检测是否有数据）
device_data_flags = {}  # {node_id: {"has_can_data": False, "has_udp_data": False}}


def check_node_online(network, node_id, eds_filename, timeout=2.0):
    """
    检测CAN节点是否在线
    
    参数:
        network: CANopen网络对象
        node_id (int): 节点ID
        eds_filename (str): EDS文件路径
        timeout (float): 超时时间（秒）
        
    返回:
        bool: True表示节点在线，False表示节点不在线
    """
    try:
        # 尝试添加节点（如果节点不在线，会抛出异常）
        node = network.add_node(node_id, eds_filename)
        
        # 尝试读取设备信息验证节点是否真正在线
        try:
            vendor_id = node.sdo[0x1018][1].read(timeout=timeout).raw
            # 如果成功读取，说明节点在线
            return True
        except Exception:
            # 读取失败，节点可能不在线
            try:
                network.remove_node(node_id)
            except:
                pass
            return False
    except Exception:
        # 添加节点失败，节点不在线
        return False


def detect_can_bustype(interface):
    """
    根据接口名称和操作系统自动检测CAN总线类型
    
    参数:
        interface (str): CAN接口名称或路径
        
    返回:
        str: CAN总线类型 ('socketcan' 或 'slcan')
    """
    system = platform.system().lower()
    
    # Linux系统：通常使用socketcan（can0, can1等）
    if system == 'linux':
        # 如果接口名是 can0, can1 等，使用 socketcan
        if interface.startswith('can') and interface[3:].isdigit():
            return 'socketcan'
        # 如果是 /dev/ 路径，可能是 slcan 设备
        elif interface.startswith('/dev/'):
            return 'slcan'
        # 默认使用 socketcan
        else:
            return 'socketcan'
            
    elif system == 'windows':
        # windows系统：通常使用 slcan（USB转CAN适配器）
        if interface.startswith('COM'):
            return 'slcan'
        else:
            return 'slcan'

    # macOS系统：通常使用 slcan（USB转CAN适配器）
    elif system == 'darwin':
        # macOS上通常是 /dev/cu.* 或 /dev/tty.* 格式
        if interface.startswith('/dev/'):
            return 'slcan'
        else:
            return 'slcan'
    
    # 其他系统：默认使用 socketcan
    else:
        return 'slcan'


def parse_udp_payload(data: bytes):
    """
    解析UDP数据包
    
    参数:
        data (bytes): UDP接收到的原始数据
        
    返回:
        dict: 解析后的数据字典，包含x, y, angle, code等字段
    """
    try:
        text = data.decode(errors="ignore").strip("\x00").strip()
        body = text.strip("()")

        # 同时兼容 ; 和 ,
        if ";" in body:
            fields = body.split(";")
        else:
            fields = body.split(",")

        # 处理空字段，但保留索引对应关系
        processed_fields = []
        for f in fields:
            if f == "":
                processed_fields.append("0")  # 空字段设置为0
            else:
                processed_fields.append(f)

        # 检查字段数量
        if len(processed_fields) < 8:
            # 使用全局logger记录解析错误（因为此时还没有device_logger）
            logger.error(f"UDP数据解析错误 - 字段数量不足: {len(processed_fields)}, 期望至少8个")
            logger.error(f"UDP数据解析错误 - 原始数据: {text}")
            logger.error(f"UDP数据解析错误 - 处理后的字段: {processed_fields}")
            raise ValueError(f"Invalid field count: {len(processed_fields)}")

        # 解析字段
        # 注意：UDP中的codetime字段单位是0.1ms，需要除以1000转换为ms
        # 例如：14466 -> 14.466ms
        codetime_raw = int(processed_fields[4])
        codetime_ms = codetime_raw / 1000.0  # 转换为毫秒
        
        return {
            "x": float(processed_fields[0]),
            "y": float(processed_fields[1]),
            "angle": float(processed_fields[2]),
            "code": processed_fields[3],  # 可能为空
            "codetime": codetime_ms,   # 解码时间（已转换为毫秒）
            "codetime_raw": codetime_raw,  # 原始解码时间值（0.1ms单位，用于调试）
            "decode_complete_time": int(processed_fields[5]),   # 解码完成时间
            "sequence_number": int(processed_fields[6]),   # 序列号
            "exposure_timestamp": int(processed_fields[7]),   # 曝光时间戳
            "raw": text,
        }

    except Exception as e:
        # 使用全局logger记录解析错误（因为此时还没有device_logger）
        logger.error(f"UDP数据解析异常 - 原始数据: {data}, 错误信息: {e}")
        return None


def udp_seq_check(node_id, recv_seq, device_logger, window=2):
    """
    UDP序列号检查函数，用于检测丢包、乱序、重复
    
    参数:
        node_id (int): 设备节点ID
        recv_seq (int): 接收到的序列号（支持32位，0 ~ 0xFFFFFFFF）
        device_logger: 设备专用logger
        window (int): 乱序窗口大小，默认2（允许2个包的乱序）
    
    返回:
        None（直接修改全局状态）
    
    说明:
        - 序列号支持32位，不进行盲目的位运算回绕
        - 只有在 last_seq 接近最大值（> 0xFFFFFF00）且 recv_seq < 1000 时才认为发生回绕
        - 明确的向前跳（recv_seq > expected_seq）就是丢包
    """
    with device_locks[node_id]:
        state = device_udp_seq_state[node_id]
        last_seq = state["last_seq"]

        # 第一个包
        if last_seq is None:
            state["last_seq"] = recv_seq
            state["received"] += 1
            device_logger.debug(f"UDP序列号初始化 - 第一个包序列号: {recv_seq}")
            return

        # 计算期望序列号（简单递增，不进行位运算）
        expected_seq = last_seq + 1

        # ✅ 正常到达（序列号连续）
        if recv_seq == expected_seq:
            state["last_seq"] = recv_seq
            state["received"] += 1
            return

        # ✅ 明确的"向前跳" → 丢包
        if recv_seq > expected_seq:
            lost_count = recv_seq - expected_seq
            state["lost"] += lost_count
            state["last_seq"] = recv_seq
            state["received"] += 1
            
            # 根据累计丢包率决定日志级别
            # 丢包率 = 丢包数 / (接收包数 + 丢包数)
            total_sent = state["received"] + state["lost"]
            if total_sent > 0:
                loss_rate = (state["lost"] / total_sent) * 100
                if loss_rate >= 5.0:  # 丢包率 >= 5%：WARNING
                    device_logger.warning(
                        f"UDP序列号缺失检测 - 期望序列号: {expected_seq}, 实际序列号: {recv_seq}, "
                        f"缺失包数: {lost_count}, 接收包总数: {state['received']}, 丢包数: {state['lost']}, "
                        f"总丢包率: {loss_rate:.2f}% (丢包数/(接收包数+丢包数))"
                    )
                else:  # 丢包率 < 5%：INFO
                    device_logger.info(
                        f"UDP序列号缺失检测 - 期望序列号: {expected_seq}, 实际序列号: {recv_seq}, "
                        f"缺失包数: {lost_count}, 接收包总数: {state['received']}, 丢包数: {state['lost']}, "
                        f"总丢包率: {loss_rate:.2f}% (丢包数/(接收包数+丢包数))"
                    )
            return

        # ✅ 回绕判断（只在 last_seq 很大时允许）
        # 条件：last_seq > 0xFFFFFF00 (接近32位最大值) 且 recv_seq < 1000 (从0附近重新开始)
        if last_seq > 0xFFFFFF00 and recv_seq < 1000:
            device_logger.info(
                f"UDP序列号回绕检测 - 上次序列号: {last_seq}, 接收序列号: {recv_seq}, "
                f"这是正常的序列号回绕（32位溢出）"
            )
            state["last_seq"] = recv_seq
            state["received"] += 1
            return

        # ✅ 乱序 / 重复（向后）
        diff = last_seq - recv_seq
        if diff <= window:
            # 在窗口内：乱序
            state["reordered"] += 1
            state["received"] += 1
            device_logger.warning(
                f"UDP乱序包检测 - 接收序列号: {recv_seq}, 上次序列号: {last_seq}, "
                f"期望序列号: {expected_seq}, 累计乱序: {state['reordered']}"
            )
            # 乱序包不更新last_seq，等待正确的包到达
        else:
            # 超出窗口：重复或异常
            state["duplicate"] += 1
            state["received"] += 1
            device_logger.warning(
                f"UDP重复/异常包检测 - 接收序列号: {recv_seq}, 上次序列号: {last_seq}, "
                f"期望序列号: {expected_seq}, 累计重复/异常: {state['duplicate']}"
            )
            # 重复包不更新last_seq


def on_can_reading(node_id, capture_timestamp, device_logger):
    """
    CAN数据接收回调，记录时间戳并在滑动窗口内匹配UDP
    
    参数:
        node_id (int): 设备节点ID
        capture_timestamp (int): CAN捕获时间戳（解码完成时间戳）
        device_logger: 设备专用logger
    """
    current_time = time.time() * 1000  # 当前时间（毫秒）
    
    with device_locks[node_id]:
        # 添加CAN时间戳到缓存（带到达时间）
        device_timestamps[node_id]["can"].append((capture_timestamp, current_time))
        
        # 清理过期的CAN时间戳（超过时间窗口3倍，给UDP更多匹配机会）
        max_age = ALIGN_WINDOW_MS * 3
        device_timestamps[node_id]["can"] = [
            (ts, arr_time) for ts, arr_time in device_timestamps[node_id]["can"]
            if current_time - arr_time < max_age
        ]
        
        # 滑动窗口匹配：CAN时间戳与UDP时间戳匹配（允许±30ms的时间戳差异和到达时间差异）
        matched_count = 0
        unmatched_can = []
        matched_udp_indices = set()  # 记录已匹配的UDP索引，避免重复匹配
        
        for idx, (can_ts, can_arr_time) in enumerate(device_timestamps[node_id]["can"]):
            # 查找滑动窗口内的UDP时间戳
            matched = False
            for udp_idx, (udp_ts, udp_arr_time) in enumerate(device_timestamps[node_id]["udp"]):
                if udp_idx in matched_udp_indices:
                    continue  # 已匹配的UDP不再参与匹配
                
                # 时间戳匹配：允许±30ms的时间戳值差异和到达时间差异（滑动窗口）
                ts_diff = abs(can_ts - udp_ts)
                arr_time_diff = abs(can_arr_time - udp_arr_time)
                
                if ts_diff <= TS_MATCH_TOLERANCE and arr_time_diff <= ALIGN_WINDOW_MS:
                    matched = True
                    matched_count += 1
                    matched_udp_indices.add(udp_idx)
                    break
            
            if not matched:
                # 检查是否还在等待窗口内（允许更长的等待时间）
                if current_time - can_arr_time < ALIGN_WINDOW_MS * 2:
                    # 还在等待窗口内，不统计为未对齐
                    pass
                else:
                    # 超过等待窗口，统计为未对齐（但降级为DEBUG）
                    unmatched_can.append(can_ts)
        
        # 统计UDP未对齐的数量（使用滑动窗口）
        unmatched_udp = []
        for idx, (udp_ts, udp_arr_time) in enumerate(device_timestamps[node_id]["udp"]):
            if idx in matched_udp_indices:
                continue  # 已匹配的跳过
            
            matched = False
            for can_ts, can_arr_time in device_timestamps[node_id]["can"]:
                ts_diff = abs(can_ts - udp_ts)
                arr_time_diff = abs(can_arr_time - udp_arr_time)
                
                if ts_diff <= TS_MATCH_TOLERANCE and arr_time_diff <= ALIGN_WINDOW_MS:
                    matched = True
                    break
            
            if not matched:
                if current_time - udp_arr_time < ALIGN_WINDOW_MS * 2:
                    # 还在等待窗口内
                    pass
                else:
                    unmatched_udp.append(udp_ts)
        
        # 时间戳未对齐降级为DEBUG级别（不是WARNING），因为这是正常的网络抖动
        if len(unmatched_can) > 0 or len(unmatched_udp) > 0:
            device_logger.debug(
                f"时间戳对齐统计（滑动窗口） - "
                f"CAN时间戳存在但UDP未对齐: {len(unmatched_can)}, "
                f"UDP时间戳存在但CAN未对齐: {len(unmatched_udp)}, "
                f"成功匹配: {matched_count}"
            )
        else:
            # 只在DEBUG级别输出成功匹配信息，避免日志过多
            device_logger.debug(
                f"时间戳对齐统计 - 成功匹配: {matched_count}, "
                f"CAN缓存: {len(device_timestamps[node_id]['can'])}, "
                f"UDP缓存: {len(device_timestamps[node_id]['udp'])}"
            )


def udp_data_parser_thread(node_id, udp_port, device_logger, expected_source_ip=None, bind_ip="0.0.0.0"):
    """
    UDP数据解析线程
    
    参数:
        node_id (int): 设备节点ID
        udp_port (int): UDP监听端口
        device_logger: 设备专用logger
        expected_source_ip (str, optional): 期望的UDP来源IP（用于诊断）
        bind_ip (str): UDP绑定的IP地址，默认0.0.0.0（所有网卡）
    """
    import subprocess
    import errno
    
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    
    # 优化UDP socket配置：增加接收缓冲区（4MB），减少丢包
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)  # 4MB接收缓冲区
        actual_buf_size = sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
        device_logger.info(f"UDP接收缓冲区大小: {actual_buf_size / 1024 / 1024:.2f}MB")
    except Exception as e:
        device_logger.warning(f"设置UDP接收缓冲区失败: {e}，使用系统默认值")
    
    udp_packet_count = 0  # 最近10秒收到的UDP包总数（包括解析失败的）
    total_packet_count = 0  # 累计收到的UDP包总数
    filtered_packet_count = 0  # 最近10秒被过滤的UDP包数量（IP不匹配）
    total_filtered_count = 0  # 累计被过滤的UDP包数量
    parsed_success_count = 0  # 最近10秒解析成功的UDP包数量
    total_parsed_success = 0  # 累计解析成功的UDP包数量
    last_stat_time = time.time()
    source_ip_stats = {}  # 统计各来源IP的包数量（最近10秒）
    total_source_ip_stats = {}  # 累计统计各来源IP的包数量
    
    # ========== 诊断点1: 网卡绑定诊断 ==========
    device_logger.info(f"UDP绑定配置 - 绑定IP: {bind_ip}, 端口: {udp_port}")
    device_logger.info(f"UDP诊断提示 - 设备 {node_id} 期望从 {expected_source_ip or '任意IP'} 接收UDP数据包")
    
    # ========== 诊断点2: 端口冲突检测 ==========
    try:
        sock.bind((bind_ip, udp_port))
        device_logger.info(f"UDP端口绑定成功 - {bind_ip}:{udp_port}")
    except OSError as e:
        error_msg = f"UDP端口绑定失败 - {bind_ip}:{udp_port}"
        if e.errno == errno.EADDRINUSE:
            error_msg += f" (端口已被占用, errno={e.errno})"
            device_logger.error(error_msg)
            device_logger.error(f"端口冲突诊断 - 请检查是否有其他进程占用端口 {udp_port}")
            device_logger.error(f"诊断命令: ss -lunp | grep {udp_port} 或 netstat -ulnp | grep {udp_port}")
        elif e.errno == errno.EADDRNOTAVAIL:
            error_msg += f" (IP地址不可用, errno={e.errno})"
            device_logger.error(error_msg)
            device_logger.error(f"网卡诊断 - 绑定IP {bind_ip} 不存在或不可用，请检查网卡配置")
        else:
            error_msg += f" (errno={e.errno}, {e})"
            device_logger.error(error_msg)
        return
    
    # ========== 诊断点3: 打印本机所有监听UDP端口 ==========
    try:
        # 尝试执行系统命令检查端口
        result = subprocess.run(
            ['ss', '-lunp'], 
            capture_output=True, 
            text=True, 
            timeout=2
        )
        if result.returncode == 0:
            # 查找当前端口
            port_lines = [line for line in result.stdout.split('\n') if f':{udp_port}' in line]
            if port_lines:
                device_logger.info(f"系统端口检查 - 端口 {udp_port} 监听状态:")
                for line in port_lines:
                    device_logger.info(f"  {line.strip()}")
            else:
                device_logger.warning(f"系统端口检查 - 未找到端口 {udp_port} 的监听状态（可能命令执行失败）")
        else:
            device_logger.info(f"系统端口检查 - 无法执行 'ss' 命令，请手动检查: ss -lunp | grep {udp_port}")
    except (subprocess.TimeoutExpired, FileNotFoundError, subprocess.SubprocessError):
        # 如果ss命令不可用，提供替代方案
        device_logger.info(f"系统端口检查 - 建议手动执行: ss -lunp | grep {udp_port} 或 netstat -ulnp | grep {udp_port}")
    
    try:
        sock.settimeout(1.0)  # 设置超时，用于定期输出统计
        device_logger.info(f"UDP数据解析器启动完成 - 监听 {bind_ip}:{udp_port}")

        while True:
            try:
                data, addr = sock.recvfrom(1024)
                source_ip, source_port = addr
                udp_packet_count += 1
                total_packet_count += 1
                
                # 统计来源IP（最近10秒）
                if source_ip not in source_ip_stats:
                    source_ip_stats[source_ip] = 0
                source_ip_stats[source_ip] += 1
                
                # 累计统计来源IP
                if source_ip not in total_source_ip_stats:
                    total_source_ip_stats[source_ip] = 0
                total_source_ip_stats[source_ip] += 1
                
                # 移除常规DEBUG日志，减少IO开销（只在异常时输出）
                # 注释掉以减少日志IO对UDP接收的影响
                # device_logger.debug(
                #     f"UDP原始数据接收 - 来源IP: {source_ip}, 来源端口: {source_port}, "
                #     f"数据长度: {len(data)}字节, 前32字节(hex): {data[:32].hex()}"
                # )
                
                # ========== 诊断点4: 区分「没包」vs「包被过滤」==========
                # 如果来源IP不匹配期望值，记录警告并统计
                if expected_source_ip and source_ip != expected_source_ip:
                    filtered_packet_count += 1
                    total_filtered_count += 1
                    device_logger.warning(
                        f"UDP来源IP不匹配（已过滤） - 收到来自 {source_ip}:{source_port} 的UDP包, "
                        f"但期望来自 {expected_source_ip}, 数据长度: {len(data)}字节"
                    )
                    # 被过滤的包不继续处理
                    continue
                
                # 解析UDP数据
                parsed = parse_udp_payload(data)
                if not parsed:
                    device_logger.warning(
                        f"UDP数据解析失败 - 来源IP: {source_ip}, 来源端口: {source_port}, "
                        f"原始数据(hex): {data.hex()}, 原始数据(ascii): {data.decode('ascii', errors='replace')}"
                    )
                    continue

                # 解析成功
                parsed_success_count += 1
                total_parsed_success += 1

                # ========== UDP序列号检查（丢包统计）==========
                seq = parsed.get("sequence_number")
                if seq is not None:
                    udp_seq_check(node_id, seq, device_logger)

                # 记录UDP数据详细信息
                device_logger.info(
                    f"收到UDP数据包 - 来源IP: {source_ip}, 来源端口: {source_port}, "
                    f"完整内容: {parsed.get('raw', 'N/A')}, "
                    f"X坐标: {parsed.get('x', 'N/A')}, Y坐标: {parsed.get('y', 'N/A')}, "
                    f"角度: {parsed.get('angle', 'N/A')}, 解码时间: {parsed.get('codetime', 'N/A')}ms, "
                    f"解码完成时间戳: {parsed.get('decode_complete_time', 'N/A')}, "
                    f"序列号: {parsed.get('sequence_number', 'N/A')}"
                )

                # 记录UDP时间戳到缓存（带到达时间）
                current_time = time.time() * 1000  # 当前时间（毫秒）
                with device_locks[node_id]:
                    device_timestamps[node_id]["udp"].append((parsed["decode_complete_time"], current_time))
                    # 标记已收到UDP数据（在锁内设置，确保线程安全）
                    if not device_data_flags[node_id]["has_udp_data"]:
                        device_data_flags[node_id]["has_udp_data"] = True
                        device_logger.info(f"首次收到UDP数据 - 时间戳: {parsed['decode_complete_time']}")
                    
                    # 清理过期的UDP时间戳（超过时间窗口3倍，给CAN更多匹配机会）
                    max_age = ALIGN_WINDOW_MS * 3
                    device_timestamps[node_id]["udp"] = [
                        (ts, arr_time) for ts, arr_time in device_timestamps[node_id]["udp"]
                        if current_time - arr_time < max_age
                    ]
                    
            except socket.timeout:
                # 超时，定期输出统计信息
                current_time = time.time()
                if current_time - last_stat_time >= 10.0:  # 每10秒输出一次统计
                    # ========== 标准UDP诊断结论模板 ==========
                    if udp_packet_count == 0 and total_packet_count == 0:
                        # 情况A: 完全没包（设备没发）
                        device_logger.warning(
                            f"【UDP诊断 - 情况A: 设备未发送UDP】\n"
                            f"  端口 {udp_port} 在最近10秒内未收到任何UDP数据包\n"
                            f"  累计统计: 总共收到 0 个UDP包\n"
                            f"  结论: 100% 是设备 {node_id} 的UDP配置或业务逻辑问题\n"
                            f"  检查项:\n"
                            f"    1. 设备UDP目标IP是否正确（当前期望: {expected_source_ip or '任意'}）\n"
                            f"    2. 设备UDP目标端口是否为 {udp_port}\n"
                            f"    3. 设备UDP传输模式是否已启用（trans_type=3）\n"
                            f"    4. 设备网络连接是否正常\n"
                            f"    5. 防火墙是否阻止了UDP包"
                        )
                    elif udp_packet_count == 0 and total_packet_count > 0:
                        # 最近10秒没包，但之前有包（可能设备停止发送）
                        device_logger.warning(
                            f"【UDP诊断 - 设备停止发送】\n"
                            f"  端口 {udp_port} 在最近10秒内未收到UDP包\n"
                            f"  累计统计: 总共收到 {total_packet_count} 个UDP包\n"
                            f"  累计来源IP统计: {dict(total_source_ip_stats)}\n"
                            f"  结论: 设备之前发送过UDP，但现在停止了"
                        )
                    elif filtered_packet_count > 0:
                        # 情况B: 设备发了，但IP/端口不对（被过滤）
                        device_logger.warning(
                            f"【UDP诊断 - 情况B: IP/端口不匹配】\n"
                            f"  端口 {udp_port} 在最近10秒内收到 {udp_packet_count} 个UDP包\n"
                            f"  被过滤数量: {filtered_packet_count} 个（IP不匹配）\n"
                            f"  解析成功数量: {parsed_success_count} 个\n"
                            f"  来源IP统计: {dict(source_ip_stats)}\n"
                            f"  累计统计: 总共收到 {total_packet_count} 个, 被过滤 {total_filtered_count} 个\n"
                            f"  结论: 设备发送了UDP，但来源IP不匹配期望值 {expected_source_ip}\n"
                            f"  检查项:\n"
                            f"    1. 设备UDP目标IP配置错误（当前收到来自: {list(source_ip_stats.keys())}）\n"
                            f"    2. 设备UDP目标端口可能错误"
                        )
                    elif parsed_success_count == 0 and udp_packet_count > 0:
                        # 情况C: 收到了，但解析失败
                        device_logger.warning(
                            f"【UDP诊断 - 情况C: 数据解析失败】\n"
                            f"  端口 {udp_port} 在最近10秒内收到 {udp_packet_count} 个UDP包\n"
                            f"  解析成功数量: 0 个\n"
                            f"  来源IP统计: {dict(source_ip_stats)}\n"
                            f"  累计统计: 总共收到 {total_packet_count} 个, 解析成功 {total_parsed_success} 个\n"
                            f"  结论: 协议字段理解错误或数据格式不一致"
                        )
                    else:
                        # 正常情况
                        device_logger.info(
                            f"【UDP接收统计 - 正常】\n"
                            f"  端口 {udp_port} 在最近10秒内收到 {udp_packet_count} 个UDP包\n"
                            f"  解析成功: {parsed_success_count} 个\n"
                            f"  被过滤: {filtered_packet_count} 个\n"
                            f"  来源IP统计: {dict(source_ip_stats)}\n"
                            f"  累计统计: 总共收到 {total_packet_count} 个, 解析成功 {total_parsed_success} 个, 被过滤 {total_filtered_count} 个"
                        )
                    
                    # ========== UDP序列号统计（序列号缺失、乱序、重复）- 累计统计 ==========
                    with device_locks[node_id]:
                        seq_state = device_udp_seq_state[node_id]
                        if seq_state["received"] > 0 or seq_state["lost"] > 0:
                            # 丢包率 = 丢包数 / (接收包数 + 丢包数) - 基于累计统计
                            total_sent = seq_state["received"] + seq_state["lost"]
                            loss_rate = (seq_state["lost"] / total_sent) * 100 if total_sent > 0 else 0
                            
                            # 根据丢包率决定日志级别
                            # 注意：这是实时累计总丢包率（从开始到现在的所有数据），不是最近10秒的丢包率
                            if loss_rate >= 5.0:
                                device_logger.warning(
                                    f"【UDP序列号统计（实时累计总统计）】\n"
                                    f"  接收包总数: {seq_state['received']}, "
                                    f"丢包数: {seq_state['lost']}, "
                                    f"乱序数: {seq_state['reordered']}, "
                                    f"重复/异常数: {seq_state['duplicate']}, "
                                    f"总丢包率: {loss_rate:.2f}% (丢包数/(接收包数+丢包数)) (≥5%，警告)"
                                )
                            else:
                                device_logger.info(
                                    f"【UDP序列号统计（实时累计总统计）】\n"
                                    f"  接收包总数: {seq_state['received']}, "
                                    f"丢包数: {seq_state['lost']}, "
                                    f"乱序数: {seq_state['reordered']}, "
                                    f"重复/异常数: {seq_state['duplicate']}, "
                                    f"总丢包率: {loss_rate:.2f}% (丢包数/(接收包数+丢包数))"
                                )
                            
                            # 只有丢包率 >= 5% 时才输出警告
                            if loss_rate >= 5.0:
                                device_logger.warning(
                                    f"UDP序列号缺失警告 - 接收包总数: {seq_state['received']}, 丢包数: {seq_state['lost']}, "
                                    f"总丢包率: {loss_rate:.2f}% (≥5%)，可能原因: 网络拥塞/交换机问题/CPU负载过高"
                                )
                            
                            # 乱序包降级为INFO（除非数量很大）
                            if seq_state["reordered"] > 0:
                                reorder_rate = (seq_state["reordered"] / seq_state["received"]) * 100 if seq_state["received"] > 0 else 0
                                if reorder_rate >= 10.0:  # 乱序率 >= 10%：WARNING
                                    device_logger.warning(
                                        f"UDP乱序警告 - 检测到 {seq_state['reordered']} 个乱序包（乱序率: {reorder_rate:.2f}%），"
                                        f"可能原因: 多路径路由/线程调度延迟"
                                    )
                                else:
                                    device_logger.info(
                                        f"UDP乱序 - 检测到 {seq_state['reordered']} 个乱序包（乱序率: {reorder_rate:.2f}%）"
                                    )
                    
                    last_stat_time = current_time
                    udp_packet_count = 0
                    filtered_packet_count = 0
                    parsed_success_count = 0
                    source_ip_stats = {}
                continue

    except Exception as e:
        device_logger.error(f"UDP数据解析线程错误: {e}")
        device_logger.error(traceback.format_exc())
    finally:
        try:
            sock.close()
            device_logger.info(f"UDP socket已关闭 - 端口 {udp_port}")
        except:
            pass


def create_device_logger(node_id, log_filename):
    """
    为设备创建独立的logger
    
    参数:
        node_id (int): 设备节点ID
        log_filename (str): 日志文件名
        
    返回:
        logger: 设备专用logger实例
    """
    # 创建绑定node_id的logger实例
    device_logger = logger.bind(node_id=node_id)
    
    # 添加文件handler（每个设备独立文件，使用过滤器确保只记录该设备的日志）
    device_logger.add(
        log_filename,
        level="INFO",
        rotation="10 GB",
        retention="100 days",
        compression="zip",
        format="{time} - {level} - [Node {extra[node_id]}] - {message}",
        filter=lambda record: record["extra"].get("node_id") == node_id,
        enqueue=True,  # 使用队列避免多线程写入冲突
        serialize=False,
        backtrace=True,
        diagnose=True
    )
    
    # 注意：控制台输出由全局logger处理，设备专用logger不再添加控制台handler
    # 这样可以避免重复输出，同时全局日志文件会包含所有设备的日志
    
    return device_logger


def power_output_on(voltage: float, current: float):
    """
    开启电源输出，并设置电压/电流
    """
    set_voltage_current(
        port=POWER_CONFIG['port'],
        baudrate=POWER_CONFIG['baudrate'],
        slave_address=POWER_CONFIG['slave_address'],
        voltage=voltage,
        current=current,
        power_on=True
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


def run_single_device_test(device_config, global_config, test_duration=None, stop_event=None, data_check_timeout=None, log_filename=None):
    """
    运行单个设备的测试
    
    参数:
        device_config (dict): 设备配置字典
        global_config (dict): 全局配置字典（包含interface, eds_filename等）
        test_duration (float, optional): 测试持续时间（秒），None表示无限运行
        stop_event (threading.Event, optional): 停止事件，用于外部控制停止
        data_check_timeout (float, optional): 数据检测超时时间（秒），None表示不检测
        log_filename (str, optional): 日志文件名，None表示自动生成
        
    返回:
        dict: 测试结果字典，包含：
            {
                "node_id": int,
                "status": str,  # "success" 或 "failed"
                "has_data": bool,  # 是否收到数据（CAN或UDP）
                "has_can_data": bool,  # 是否收到CAN数据
                "has_udp_data": bool,  # 是否收到UDP数据
                "stats": {...},  # 统计信息
                "error": str or None
            }
    """
    node_id = device_config["node_id"]
    udp_port = device_config["udp_listen_port"]
    
    # 使用传入的日志文件名，如果没有则生成一个（兼容旧代码）
    if log_filename is None:
        log_filename = f"dm_test_node_{node_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    
    # 创建设备专用logger
    device_logger = create_device_logger(node_id, log_filename)
    
    # 初始化设备时间戳集合和锁
    device_timestamps[node_id] = {"can": [], "udp": []}  # 改为列表，存储 (timestamp, arrival_time) 元组
    device_locks[node_id] = threading.Lock()
    
    # 初始化UDP序列号状态（用于丢包统计）
    device_udp_seq_state[node_id] = {
        "last_seq": None,
        "lost": 0,
        "reordered": 0,
        "duplicate": 0,
        "received": 0
    }
    
    # 初始化数据接收标志（用于检测是否有数据，线程间共享）
    device_data_flags[node_id] = {
        "has_can_data": False,
        "has_udp_data": False
    }
    
    data_check_start_time = time.time() if data_check_timeout else None
    
    try:
        device_logger.info(f"开始设备 {node_id} 测试")
        device_logger.info(f"UDP端口: {udp_port}, IP: {device_config.get('target_ip', 'N/A')}")
        
        # 创建CANopen网络连接
        network = canopen.Network()
        interface = global_config["interface"]
        
        # 自动检测CAN总线类型（根据操作系统和接口名称）
        bustype = detect_can_bustype(interface)
        device_logger.info(f"检测到系统: {platform.system()}, CAN接口: {interface}, 总线类型: {bustype}")
        
        device_logger.info(f"尝试连接CAN接口: {interface} (类型: {bustype})")
        try:
            network.connect(channel=interface, bustype=bustype)
            device_logger.info(f"CAN接口连接成功")
        except Exception as e:
            device_logger.error(f"CAN接口连接失败: {e}")
            device_logger.info(f"提示: Linux系统请确保CAN接口已配置（如: sudo ip link set can0 up type can bitrate 1000000）")
            raise
        
        # 创建设备参数字典（用于AllcanDm初始化）
        device_args_dict = {
            'node_id': node_id,
            'eds_filename': global_config['eds_filename'],
            'threshold': device_config.get('threshold', 2350),
            'led': device_config.get('led', 5),
            'exposure': device_config.get('exposure', 250),
            'dm_size_mm': device_config.get('dm_size_mm', 230),
            'dm_size': device_config.get('dm_size', 12),
            'nominal_distance': device_config.get('nominal_distance', 70),
            'broadcast': device_config.get('broadcast', 1),
            'ignore_vl53': device_config.get('ignore_vl53', 1),
            'operation_mode': device_config.get('operation_mode', 3),
            'datamatrix_dense_offset': device_config.get('datamatrix_dense_offset', -10),
            'decode_max_time_ms': device_config.get('decode_max_time_ms', 10000),
            'gain': device_config.get('gain', 10),
            'trans_type': device_config.get('trans_type', 3),
            'target_ip': device_config.get('target_ip', ''),
            'target_udp_port': device_config.get('target_udp_port', udp_port)
        }
        
        # 创建AllcanDm实例
        device_logger.info(f"初始化ALLCAN-DM设备")
        dm = AllcanDm(network, device_args_dict, bare_minimum=True, force_reset=False)
        
        device_logger.info(
            f"ALLCAN DM设备信息 - 节点: {dm.node_id}, 版本: {dm.version}, 序列号: 0x{dm.serial_number:x}"
        )
        
        # 配置设备
        device_logger.info("配置设备参数")
        dm.config_dm(print_config=False)
        
        # 启动TPDO读取（无回调模式，手动读取）
        device_logger.info("启动TPDO读取")
        dm.start_tpdo_readings_no_callback()
        
        # 设置操作状态
        dm.node.nmt.state = "OPERATIONAL"
        
        # 启动UDP数据解析线程（如果启用）
        udp_thread = None
        if device_config.get('trans_type', 3) == 3:  # UDP模式
            expected_source_ip = device_config.get('target_ip', None)  # 期望的UDP来源IP
            bind_ip = device_config.get('bind_ip', '0.0.0.0')  # UDP绑定IP，默认0.0.0.0（所有网卡）
            device_logger.info(f"启动UDP数据解析线程，端口: {udp_port}, 绑定IP: {bind_ip}, 期望来源IP: {expected_source_ip or '任意'}")
            udp_thread = threading.Thread(
                target=udp_data_parser_thread,
                args=(node_id, udp_port, device_logger, expected_source_ip, bind_ip),
                daemon=True
            )
            udp_thread.start()
        
        # 开始测试循环
        count = 0  # 总扫码次数（CAN TPDO数据）
        valid_count = 0  # 扫码成功次数（status == 0）
        fail_count = 0  # 扫码失败次数（status != 0）
        decode_time_list = []  # 成功扫码的解码时间列表
        timeout_count = 0  # 扫码超时次数（解码时间 > 15ms）
        
        device_logger.info("开始连续扫码测试...")
        if test_duration:
            device_logger.info(f"测试持续时间: {test_duration}秒")
        if data_check_timeout:
            device_logger.info(f"数据检测超时: {data_check_timeout}秒（上电后{data_check_timeout}秒内必须收到数据）")
        
        test_start_time = time.time()
        
        try:
            while True:
                # 检查是否达到测试持续时间
                if test_duration and (time.time() - test_start_time) >= test_duration:
                    device_logger.info(f"达到测试持续时间 ({test_duration}秒)，停止测试")
                    break
                
                # 检查停止事件
                if stop_event and stop_event.is_set():
                    device_logger.info("收到停止信号，停止测试")
                    break
                
                # 检查数据检测超时（上电后90秒内必须收到数据）
                if data_check_timeout and data_check_start_time:
                    elapsed = time.time() - data_check_start_time
                    if elapsed >= data_check_timeout:
                        if not has_can_data and not has_udp_data:
                            device_logger.error(
                                f"数据检测超时 - 上电后{data_check_timeout}秒内未收到任何数据（CAN和UDP都没有）"
                            )
                            device_logger.error("保持设备上电状态，结束测试")
                            # 返回无数据状态
                            return {
                                "node_id": node_id,
                                "status": "failed",
                                "has_data": False,
                                "has_can_data": False,
                                "has_udp_data": False,
                                "stats": {
                                    "count": count,
                                    "valid_count": valid_count,
                                    "fail_count": fail_count,
                                    "timeout_count": timeout_count,
                                },
                                "error": f"上电后{data_check_timeout}秒内未收到任何数据"
                            }
                        else:
                            # 已经收到数据，不再检查超时
                            data_check_start_time = None
                
                try:
                    # 等待TPDO4数据（包含解码完成时间戳）
                    try:
                        dm.node.tpdo[4].wait_for_reception(timeout=5.0)
                    except (canopen.exceptions.TimeoutError, Exception) as timeout_error:
                        # wait_for_reception 超时是正常的，继续循环等待
                        # 但需要检查是否达到总测试时长和数据检测超时
                        if test_duration and (time.time() - test_start_time) >= test_duration:
                            device_logger.info(f"达到测试持续时间 ({test_duration}秒)，停止测试")
                            break
                    if data_check_timeout and data_check_start_time:
                        elapsed = time.time() - data_check_start_time
                        has_can = device_data_flags[node_id]["has_can_data"]
                        has_udp = device_data_flags[node_id]["has_udp_data"]
                        if elapsed >= data_check_timeout and not has_can and not has_udp:
                            device_logger.error(
                                f"数据检测超时 - 上电后{data_check_timeout}秒内未收到任何数据"
                            )
                            return {
                                "node_id": node_id,
                                "status": "failed",
                                "has_data": False,
                                "has_can_data": False,
                                "has_udp_data": False,
                                "stats": {
                                    "count": count,
                                    "valid_count": valid_count,
                                    "fail_count": fail_count,
                                    "timeout_count": timeout_count,
                                },
                                "error": f"上电后{data_check_timeout}秒内未收到任何数据"
                            }
                        device_logger.debug(f"等待TPDO数据超时（5秒），继续等待...")
                        continue
                    
                    # 读取所有TPDO数据（数据来源：CAN TPDO）
                    reading = {}
                    reading["status"] = dm.node.tpdo[1]["Sensor output.Status"].raw
                    reading["x_px"] = dm.node.tpdo[1]["Sensor output.Posx px"].raw
                    reading["y_px"] = dm.node.tpdo[1]["Sensor output.Posy px"].raw
                    reading["angle"] = dm.node.tpdo[1]["Sensor output.Angle fine"].raw / 100
                    reading["Capture Timestamp"] = dm.node.tpdo[3]["Sensor output.Capture Timestamp"].raw
                    reading["Computation Time ms"] = dm.node.tpdo[4]["Sensor output.Computation Time ms"].raw
                    reading["Decode complete timestamp"] = dm.node.tpdo[4]["Sensor output.Decode complete timestamp"].raw
                    reading["Age ms"] = dm.node.tpdo[4]["Sensor output.Age ms"].raw
                    
                    # 标记已收到CAN数据
                    if not device_data_flags[node_id]["has_can_data"]:
                        device_data_flags[node_id]["has_can_data"] = True
                        device_logger.info(f"首次收到CAN数据 - 时间戳: {reading['Decode complete timestamp']}")
                    
                    # 调用CAN数据回调，进行时间戳比对
                    on_can_reading(node_id, reading["Decode complete timestamp"], device_logger)
                    
                    count += 1  # CAN TPDO数据总数
                    decode_time = reading["Computation Time ms"]
                    
                    # 判断是否扫码超时（大于15ms）
                    if decode_time > 15:
                        timeout_count += 1
                        device_logger.warning(f"扫码超时警告 - 解码时间: {decode_time}ms (超过15ms阈值)")
                    
                    # 扫码成功（status == 0）
                    if reading["status"] == 0:
                        valid_count += 1
                        decode_time_list.append(decode_time)
                        
                        # 扫码成功时立即输出详细统计信息（类似 continuous_reading_test_06dm.py）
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
                        
                        # 每10次成功扫码输出一次统计（保留原有功能）
                        if valid_count % 10 == 0:
                            avg_time = sum(decode_time_list[-10:]) / min(10, len(decode_time_list[-10:]))
                            device_logger.info(f"统计信息 - 最近10次平均解码时间: {avg_time:.2f}ms")
                    
                    # 扫码失败（status != 0）
                    if reading["status"] != 0:
                        fail_count += 1
                        device_logger.warning(
                            f"扫码失败 - 数据来源: CAN TPDO | "
                            f"状态码: {reading['status']} | "
                            f"解码时间: {decode_time}ms | "
                            f"X坐标(像素): {reading['x_px']}, Y坐标(像素): {reading['y_px']}, "
                            f"角度: {reading['angle']:.2f}°"
                        )
                    
                    # 每次扫码都输出总体统计信息（类似 continuous_reading_test_06dm.py）
                    # 明确标注数据来源：CAN TPDO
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
                    
                    # 输出状态信息（类似 continuous_reading_test_06dm.py）
                    status_desc = "成功" if reading['status'] == 0 else "失败"
                    device_logger.info(
                        f"状态信息 - 状态: {reading['status']} | "
                        f"解码时间: {decode_time} ms | "
                        f"状态说明: {status_desc}"
                    )
                    
                    # 输出详细信息（添加中文含义前缀，明确数据来源：CAN TPDO）
                    device_logger.info(
                        f"CAN TPDO数据读取 - 状态码: {reading['status']} ({status_desc}), "
                        f"解码时间: {decode_time}ms, "
                        f"X坐标(像素): {reading['x_px']}, Y坐标(像素): {reading['y_px']}, "
                        f"角度: {reading['angle']:.2f}°, "
                        f"捕获时间戳: {reading['Capture Timestamp']}, "
                        f"解码完成时间戳: {reading['Decode complete timestamp']}, "
                        f"数据年龄: {reading['Age ms']}ms"
                    )
                    
                    # 每50次扫码输出一次概要（保留原有功能，明确数据来源：CAN TPDO）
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
                    # 检查是否达到测试时长和数据检测超时
                    if test_duration and (time.time() - test_start_time) >= test_duration:
                        device_logger.info(f"达到测试持续时间 ({test_duration}秒)，停止测试")
                        break
                    if data_check_timeout and data_check_start_time:
                        elapsed = time.time() - data_check_start_time
                        has_can = device_data_flags[node_id]["has_can_data"]
                        has_udp = device_data_flags[node_id]["has_udp_data"]
                        if elapsed >= data_check_timeout and not has_can and not has_udp:
                            device_logger.error(
                                f"数据检测超时 - 上电后{data_check_timeout}秒内未收到任何数据"
                            )
                            return {
                                "node_id": node_id,
                                "status": "failed",
                                "has_data": False,
                                "has_can_data": False,
                                "has_udp_data": False,
                                "stats": {
                                    "count": count,
                                    "valid_count": valid_count,
                                    "fail_count": fail_count,
                                    "timeout_count": timeout_count,
                                },
                                "error": f"上电后{data_check_timeout}秒内未收到任何数据"
                            }
                    device_logger.error(f"读取数据错误: {e}")
                    device_logger.debug(traceback.format_exc())
                    time.sleep(0.1)
                
        except KeyboardInterrupt:
            device_logger.info("测试被用户中断")
        finally:
            # 输出最终统计（数据来源：CAN TPDO）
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
            
            # 输出时间戳对齐统计（最终统计）
            device_logger.info("=" * 60)
            device_logger.info("时间戳对齐统计（最终统计）:")
            with device_locks[node_id]:
                can_count = len(device_timestamps[node_id]["can"])
                udp_count = len(device_timestamps[node_id]["udp"])
                
                # 提取时间戳集合用于统计（兼容旧逻辑）
                can_ts_set = {ts for ts, _ in device_timestamps[node_id]["can"]}
                udp_ts_set = {ts for ts, _ in device_timestamps[node_id]["udp"]}
                udp_missing = can_ts_set - udp_ts_set
                can_missing = udp_ts_set - can_ts_set
                
                device_logger.info(f"  CAN时间戳总数: {can_count}")
                device_logger.info(f"  UDP时间戳总数: {udp_count}")
                device_logger.info(f"  CAN时间戳存在但UDP未对齐: {len(udp_missing)}")
                device_logger.info(f"  UDP时间戳存在但CAN未对齐: {len(can_missing)}")
                
                if len(udp_missing) > 0 or len(can_missing) > 0:
                    device_logger.info(
                        f"  说明: 时间戳未对齐不代表丢包，可能是UDP/CAN链路异步导致的延迟差异"
                    )
            
            # 输出UDP序列号统计（序列号缺失、乱序、重复）- 最终统计
            device_logger.info("=" * 60)
            device_logger.info("UDP序列号统计（最终统计）:")
            with device_locks[node_id]:
                seq_state = device_udp_seq_state[node_id]
                if seq_state["received"] > 0 or seq_state["lost"] > 0:
                    # 丢包率 = 丢包数 / (接收包数 + 丢包数)
                    total_sent = seq_state["received"] + seq_state["lost"]
                    loss_rate = (seq_state["lost"] / total_sent) * 100 if total_sent > 0 else 0
                    reorder_rate = (seq_state["reordered"] / seq_state["received"]) * 100 if seq_state["received"] > 0 else 0
                    duplicate_rate = (seq_state["duplicate"] / seq_state["received"]) * 100 if seq_state["received"] > 0 else 0
                    
                    device_logger.info(f"  接收包总数: {seq_state['received']}")
                    device_logger.info(f"  丢包数: {seq_state['lost']}")
                    device_logger.info(f"  丢包率: {loss_rate:.2f}% (丢包数/(接收包数+丢包数))")
                    device_logger.info(f"  乱序数: {seq_state['reordered']} (乱序率: {reorder_rate:.2f}%)")
                    device_logger.info(f"  重复/异常数: {seq_state['duplicate']} (重复率: {duplicate_rate:.2f}%)")
                    
                    # 根据丢包率决定警告级别
                    if loss_rate >= 5.0:
                        device_logger.warning(
                            f"UDP序列号缺失警告 - 接收包总数: {seq_state['received']}, 丢包数: {seq_state['lost']}, "
                            f"丢包率: {loss_rate:.2f}% (≥5%)，可能原因: 网络拥塞/交换机问题/CPU负载过高"
                        )
                    elif loss_rate > 0:
                        device_logger.info(
                            f"UDP序列号缺失 - 接收包总数: {seq_state['received']}, 丢包数: {seq_state['lost']}, "
                            f"丢包率: {loss_rate:.2f}% (<5%，正常范围)"
                        )
                    
                    # 乱序包：只有乱序率 >= 10% 才警告
                    if reorder_rate >= 10.0:
                        device_logger.warning(
                            f"UDP乱序警告 - 检测到 {seq_state['reordered']} 个乱序包（乱序率: {reorder_rate:.2f}% ≥10%），"
                            f"可能原因: 多路径路由/线程调度延迟"
                        )
                    elif seq_state["reordered"] > 0:
                        device_logger.info(
                            f"UDP乱序 - 检测到 {seq_state['reordered']} 个乱序包（乱序率: {reorder_rate:.2f}% <10%，正常范围）"
                        )
                    
                    # 重复包：只有重复率 >= 10% 才警告
                    if duplicate_rate >= 10.0:
                        device_logger.warning(
                            f"UDP重复/异常警告 - 检测到 {seq_state['duplicate']} 个重复/异常包（重复率: {duplicate_rate:.2f}% ≥10%），"
                            f"可能原因: 设备重发/网络重传"
                        )
                    elif seq_state["duplicate"] > 0:
                        device_logger.info(
                            f"UDP重复/异常 - 检测到 {seq_state['duplicate']} 个重复/异常包（重复率: {duplicate_rate:.2f}% <10%，正常范围）"
                        )
                else:
                    device_logger.warning("UDP序列号统计 - 未收到任何UDP数据包，无法进行序列号分析")
            
            device_logger.info("=" * 60)
            
            # 获取数据接收状态（从共享标志中读取）
            has_can_data = device_data_flags[node_id]["has_can_data"]
            has_udp_data = device_data_flags[node_id]["has_udp_data"]
            has_data = has_can_data or has_udp_data
            
            # 输出数据接收状态
            with device_locks[node_id]:
                can_count_final = len(device_timestamps[node_id]["can"])
                udp_count_final = len(device_timestamps[node_id]["udp"])
                device_logger.info(f"数据接收状态 - CAN数据: {has_can_data} ({can_count_final}条), UDP数据: {has_udp_data} ({udp_count_final}条)")
            
            # 清理资源
            try:
                network.disconnect()
                device_logger.info("网络连接已关闭")
            except:
                pass
        
        # 在 finally 块外准备返回结果
        has_can_data = device_data_flags[node_id]["has_can_data"]
        has_udp_data = device_data_flags[node_id]["has_udp_data"]
        has_data = has_can_data or has_udp_data
        
        result = {
            "node_id": node_id,
            "status": "success" if has_data else "failed",
            "has_data": has_data,
            "has_can_data": has_can_data,
            "has_udp_data": has_udp_data,
            "stats": {
                "count": count,
                "valid_count": valid_count,
                "fail_count": fail_count,
                "timeout_count": timeout_count,
                "success_rate": (valid_count / count * 100) if count > 0 else 0,
                "fail_rate": (fail_count / count * 100) if count > 0 else 0,
                "timeout_rate": (timeout_count / count * 100) if count > 0 else 0,
                "avg_decode_time": sum(decode_time_list) / len(decode_time_list) if decode_time_list else 0,
                "max_decode_time": max(decode_time_list) if decode_time_list else 0,
                "min_decode_time": min(decode_time_list) if decode_time_list else 0,
            },
            "error": None
        }
        
        if not has_data:
            result["error"] = "未收到任何数据（CAN和UDP都没有）"
        
        return result
        
    except Exception as e:
        error_msg = f"设备 {node_id} 测试失败: {str(e)}"
        device_logger.error(error_msg)
        device_logger.error(traceback.format_exc())
        
        # 返回错误结果
        return {
            "node_id": node_id,
            "status": "failed",
            "has_data": False,
            "has_can_data": False,
            "has_udp_data": False,
            "stats": {
                "count": count if 'count' in locals() else 0,
                "valid_count": valid_count if 'valid_count' in locals() else 0,
                "fail_count": fail_count if 'fail_count' in locals() else 0,
                "timeout_count": timeout_count if 'timeout_count' in locals() else 0,
            },
            "error": error_msg
        }


def load_config(config_file):
    """
    加载JSON配置文件
    
    参数:
        config_file (str): 配置文件路径
        
    返回:
        dict: 配置字典
    """
    try:
        with open(config_file, 'r', encoding='utf-8') as f:
            config = json.load(f)
        return config
    except Exception as e:
        logger.error(f"加载配置文件失败: {e}")
        raise


def safe_exit(signum, frame):
    """安全退出处理函数 - 停止测试流程，但保持设备上电"""
    logger.warning("\n收到中断信号，停止测试流程，但保持设备上电状态")
    sys.exit(0)


def main():
    """主函数（带电源控制循环）"""
    # 注册信号处理
    signal.signal(signal.SIGINT, safe_exit)
    signal.signal(signal.SIGTERM, safe_exit)
    
    parser = argparse.ArgumentParser(
        description="基于JSON配置的多设备ALLcanDM连续扫码测试脚本（带电源控制循环）"
    )
    
    parser.add_argument(
        "--config",
        type=str,
        required=True,
        default="devices_config.json",
        help="JSON配置文件路径"
    )
    
    parser.add_argument(
        "--to-logfile",
        action="store_true",
        help="是否输出日志到文件（每个设备已有独立日志文件）"
    )
    
    parser.add_argument(
        "--max-cycles",
        type=int,
        default=0,
        help="最大循环次数，0表示无限循环（默认：0）"
    )
    
    args = parser.parse_args()
    
    # ========== 配置全局日志文件（保存所有终端输出）==========
    # 创建全局日志文件名（包含时间戳）
    global_log_filename = f"multidevice_test_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    
    # 移除默认handler，准备重新配置
    logger.remove()
    
    # 定义日志格式函数，处理node_id可能不存在的情况
    def format_with_node_id(record):
        node_id = record["extra"].get("node_id", "SYS")
        time_str = record["time"].strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]  # 精确到毫秒
        level = record["level"].name
        name = record["name"]
        function = record["function"]
        line = record["line"]
        message = record["message"]
        return f"{time_str} | {level: <8} | {str(node_id): <2} | {name}:{function}:{line} - {message}\n"
    
    # 添加全局日志文件handler（保存所有输出，包括所有设备的日志）
    logger.add(
        global_log_filename,
        level="DEBUG",  # 使用DEBUG级别以捕获所有信息
        rotation="10 GB",
        retention="100 days",
        compression="zip",
        format=format_with_node_id,
        enqueue=True,  # 线程安全
        serialize=False,
        backtrace=True,
        diagnose=True
    )
    
    # 添加控制台handler（简化格式，用于终端显示）
    logger.add(
        sys.stdout,
        level="INFO",
        format=format_with_node_id,
        enqueue=True  # 线程安全
    )
    
    logger.info(f"全局日志文件: {global_log_filename}")
    logger.info(f"加载配置文件: {args.config}")
    
    config = load_config(args.config)
    
    # 提取全局配置
    global_config = {
        "interface": config.get("interface", "/dev/cu.usbmodem112101"),
        "eds_filename": config.get("eds_filename", "ALLCAN-DATAMATRIX.eds")
    }
    
    # 提取设备列表
    devices = config.get("devices", [])
    
    if not devices:
        logger.error("配置文件中没有找到设备配置")
        return
    
    # 打印配置信息
    print("=" * 60)
    print("多设备 ALLcanDM 测试脚本 (JSON配置模式)")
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
    
    # ========== 循环模式：循环检测CAN节点上线并计数 ==========
    if args.cycle_mode:
        logger.info(f"启用循环模式：循环检测CAN节点上线，每次上线记录为一次供电周期")
        logger.info(f"节点检测间隔: {args.check_interval}秒")
        
        # 创建CAN网络连接（用于检测节点）
        network = canopen.Network()
        interface = global_config["interface"]
        bustype = detect_can_bustype(interface)
        
        try:
            network.connect(channel=interface, bustype=bustype)
            logger.info(f"CAN接口连接成功: {interface}")
        except Exception as e:
            logger.error(f"CAN接口连接失败: {e}")
            return
        
        # 供电周期计数（每个设备独立计数）
        cycle_count = {device["node_id"]: 0 for device in devices}
        
        # 设备在线状态记录
        device_online_status = {device["node_id"]: False for device in devices}
        
        try:
            while True:
                for device_config in devices:
                    node_id = device_config["node_id"]
                    
                    try:
                        # 检测节点是否在线
                        is_online = check_node_online(network, node_id, global_config["eds_filename"], timeout=1.0)
                        
                        # 如果节点从离线变为在线，记录为一次供电周期
                        if is_online and not device_online_status[node_id]:
                            cycle_count[node_id] += 1
                            device_online_status[node_id] = True
                            logger.info(f"设备 {node_id} 上线检测 - 第 {cycle_count[node_id]} 次供电周期开始")
                            
                            # 节点上线后，启动测试（在后台线程中运行）
                            def run_device_test(device_config, cycle_num):
                                """在后台线程中运行设备测试"""
                                try:
                                    logger.info(f"设备 {device_config['node_id']} 开始第 {cycle_num} 次测试")
                                    result = run_single_device_test(device_config, global_config)
                                    logger.info(f"设备 {device_config['node_id']} 第 {cycle_num} 次测试完成: {result}")
                                    return result
                                except Exception as e:
                                    logger.error(f"设备 {device_config['node_id']} 第 {cycle_num} 次测试失败: {e}")
                                    return None
                            
                            # 在后台线程中运行测试（不阻塞主循环）
                            test_thread = threading.Thread(
                                target=run_device_test,
                                args=(device_config, cycle_count[node_id]),
                                daemon=True
                            )
                            test_thread.start()
                        
                        # 如果节点从在线变为离线
                        elif not is_online and device_online_status[node_id]:
                            device_online_status[node_id] = False
                            logger.info(f"设备 {node_id} 下线检测 - 第 {cycle_count[node_id]} 次供电周期结束")
                    
                    except Exception as e:
                        logger.debug(f"检测设备 {node_id} 状态时出错: {e}")
                
                # 等待检测间隔
                time.sleep(args.check_interval)
        
        except KeyboardInterrupt:
            logger.info(f"用户中断循环检测")
        finally:
            # 输出统计信息
            logger.info("=" * 60)
            logger.info("循环模式统计 - 供电周期计数:")
            for node_id, count in cycle_count.items():
                logger.info(f"  设备 {node_id}: {count} 次供电周期")
            logger.info("=" * 60)
            
            try:
                network.disconnect()
                logger.info("CAN接口连接已关闭")
            except:
                pass
    
    else:
        # 电源控制循环模式
        print("=" * 60)
        print("电源控制配置:")
        print("=" * 60)
        print(f"电源串口: {POWER_CONFIG['port']}")
        print(f"测试电压: {POWER_CONFIG['voltage']}V")
        print(f"测试电流: {POWER_CONFIG['current']}A")
        print(f"上电后等待时间: {POWER_CONFIG['power_on_delay']}秒")
        print(f"断电后等待时间: {POWER_CONFIG['power_off_delay']}秒")
        print(f"单次测试时长: {POWER_CONFIG['test_duration']}秒")
        print(f"数据检测超时: {POWER_CONFIG['data_check_timeout']}秒")
        if args.max_cycles > 0:
            print(f"最大循环次数: {args.max_cycles}")
        else:
            print(f"循环模式: 无限循环")
        print()
        
        # 为每个设备生成固定的日志文件名（所有循环共用同一个文件）
        startup_timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        device_log_filenames = {}
        for device in devices:
            node_id = device.get("node_id")
            device_log_filenames[node_id] = f"dm_test_node_{node_id}_{startup_timestamp}.log"
            logger.info(f"设备 {node_id} 日志文件: {device_log_filenames[node_id]}")
        
        # 电源控制循环
        cycle_count = 0
        stop_flag = threading.Event()
        
        try:
            while True:
                # 检查循环次数限制
                if args.max_cycles > 0 and cycle_count >= args.max_cycles:
                    logger.info(f"达到最大循环次数 ({args.max_cycles})，停止循环")
                    break
                
                cycle_count += 1
                logger.info("=" * 60)
                logger.info(f"第 {cycle_count} 轮测试开始")
                logger.info("=" * 60)
                
                # 1. 上电
                try:
                    power_output_on(POWER_CONFIG['voltage'], POWER_CONFIG['current'])
                    logger.info(f"等待 {POWER_CONFIG['power_on_delay']} 秒，让设备稳定...")
                    time.sleep(POWER_CONFIG['power_on_delay'])
                except Exception as e:
                    logger.error(f"上电失败: {e}")
                    logger.error("跳过本轮测试")
                    time.sleep(5)
                    continue
                
                # 2. 创建CAN网络并启动测试
                network = None
                try:
                    network = canopen.Network()
                    interface = global_config["interface"]
                    bustype = detect_can_bustype(interface)
                    
                    logger.info(f"连接CAN接口: {interface} (类型: {bustype})")
                    network.connect(channel=interface, bustype=bustype)
                    logger.info("CAN接口连接成功")
                    
                except Exception as e:
                    logger.error(f"CAN网络连接失败: {e}")
                    logger.error("保持设备上电状态，结束程序")
                    # 保持上电，结束程序
                    break
                
                # 3. 启动设备测试（并行）
                logger.info("开始并行启动所有设备...")
                logger.info("")
                
                results = []
                stop_event = threading.Event()
                
                def run_device_wrapper(device_config):
                    """设备测试包装函数，用于线程执行"""
                    node_id = device_config.get("node_id")
                    try:
                        logger.info(f"[并行] 启动设备: 节点 {node_id} - 第 {cycle_count} 轮测试")
                        # 使用固定的日志文件名，确保所有循环使用同一个文件
                        log_filename = device_log_filenames.get(node_id)
                        # 在设备日志中标记周期
                        device_logger_temp = logger.bind(node_id=node_id)
                        device_logger_temp.info(f"[Cycle {cycle_count}] 开始设备 {node_id} 测试")
                        result = run_single_device_test(
                            device_config, 
                            global_config,
                            test_duration=POWER_CONFIG['test_duration'],
                            stop_event=stop_event,
                            data_check_timeout=POWER_CONFIG['data_check_timeout'],
                            log_filename=log_filename
                        )
                        device_logger_temp.info(f"[Cycle {cycle_count}] 设备 {node_id} 测试完成")
                        return result
                    except Exception as e:
                        error_msg = str(e)
                        logger.error(f"[并行] 设备 {node_id} 测试失败: {error_msg}")
                        return {
                            "node_id": node_id,
                            "status": "failed",
                            "has_data": False,
                            "has_can_data": False,
                            "has_udp_data": False,
                            "stats": {},
                            "error": error_msg
                        }
                
                # 使用线程池并行启动所有设备
                with ThreadPoolExecutor(max_workers=len(devices)) as executor:
                    # 提交所有设备测试任务
                    future_to_device = {
                        executor.submit(run_device_wrapper, device_config): device_config
                        for device_config in devices
                    }
                    
                    # 等待所有任务完成
                    for future in as_completed(future_to_device):
                        device_config = future_to_device[future]
                        node_id = device_config.get("node_id")
                        try:
                            result = future.result()
                            results.append(result)
                            if isinstance(result, dict):
                                logger.info(f"[并行] 设备 {node_id} 完成: {result.get('status', 'unknown')}, 有数据: {result.get('has_data', False)}")
                            else:
                                logger.info(f"[并行] 设备 {node_id} 完成: {result}")
                        except Exception as e:
                            error_msg = str(e)
                            results.append({
                                "node_id": node_id,
                                "status": "failed",
                                "has_data": False,
                                "has_can_data": False,
                                "has_udp_data": False,
                                "stats": {},
                                "error": error_msg
                            })
                            logger.error(f"[并行] 设备 {node_id} 异常: {error_msg}")
                
                # 4. 分析测试结果
                logger.info("=" * 60)
                logger.info(f"第 {cycle_count} 轮测试结果:")
                logger.info("=" * 60)
                
                no_data_devices = []
                for result in results:
                    node_id = result.get("node_id")
                    status = result.get("status", "unknown")
                    has_data = result.get("has_data", False)
                    has_can_data = result.get("has_can_data", False)
                    has_udp_data = result.get("has_udp_data", False)
                    stats = result.get("stats", {})
                    error = result.get("error")
                    
                    logger.info(f"设备 {node_id}: 状态={status}, 有数据={has_data}")
                    logger.info(f"  CAN数据: {has_can_data}, UDP数据: {has_udp_data}")
                    if stats:
                        logger.info(f"  扫码次数: {stats.get('count', 0)}")
                        logger.info(f"  成功次数: {stats.get('valid_count', 0)}")
                        logger.info(f"  失败次数: {stats.get('fail_count', 0)}")
                        logger.info(f"  成功率: {stats.get('success_rate', 0):.2f}%")
                    if error:
                        logger.error(f"  错误: {error}")
                    
                    # 检查是否有设备没有收到数据
                    if not has_data:
                        no_data_devices.append(node_id)
                
                # 5. 检查是否有设备没有收到数据（90秒内）
                if no_data_devices:
                    logger.error("=" * 60)
                    logger.error(f"检测到设备在{POWER_CONFIG['data_check_timeout']}秒内未收到数据: {no_data_devices}")
                    logger.error("保持设备上电状态，结束程序")
                    logger.error("=" * 60)
                    # 保持上电，结束程序
                    break
                
                # 6. 断开CAN网络
                try:
                    if network:
                        network.disconnect()
                        logger.info("CAN网络连接已关闭")
                except:
                    pass
                
                # 7. 断电
                logger.info("测试完成，开始断电...")
                power_output_off()
                logger.info(f"等待 {POWER_CONFIG['power_off_delay']} 秒...")
                time.sleep(POWER_CONFIG['power_off_delay'])
                
                logger.info(f"已完成 {cycle_count} 轮测试")
                logger.info("=" * 60)
        
        except KeyboardInterrupt:
            logger.info("\n\n用户中断测试，保持设备上电状态...")
        finally:
            # 无论任何情况，都保持设备上电状态
            logger.info("\n" + "=" * 60)
            logger.info("测试结束 - 最终状态:")
            logger.info("=" * 60)
            logger.info(f"总循环次数: {cycle_count}")
            logger.info("设备将保持上电状态，便于调试和问题复现")
            logger.info("=" * 60)
            
            # 确保设备处于上电状态
            try:
                power_output_on(POWER_CONFIG['voltage'], POWER_CONFIG['current'])
                logger.info("已确保设备处于上电状态")
            except Exception as e:
                logger.warning(f"确保上电状态时出错: {e}，但设备可能已处于上电状态")
            
            logger.info("测试完成。")


if __name__ == "__main__":
    main()