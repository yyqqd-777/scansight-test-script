"""
ALLCAN-DM 设备测试共享库

本模块提供了与 ALLCAN-DM 数据矩阵扫描设备通信和控制的核心功能。
主要功能包括：
- CANopen 网络通信管理
- ALLCAN-DM 设备初始化和配置
- 导轨（Rail）伺服电机控制
- TPDO（传输过程数据对象）数据读取
- 固件升级（OTA）功能
- 图像获取和处理
"""

import canopen
import time
import zlib
import struct
import os
from loguru import logger

# 绑定默认 node_id，避免日志格式错误
logger = logger.bind(node_id="SYS")
import sys
import math
from functools import partial
import numpy as np
import cv2
import configparser
import can
import threading


# 添加父目录到路径，以便导入 cia402 模块
sys.path.append("..")
from cia402 import FlowServo

# ============================================================================
# 版本控制常量
# ============================================================================
REV_MAJOR = 0          # 主版本号
REV_MINOR = 1          # 次版本号
REV_PATCH_MIN = 2      # 最小补丁版本号
EDS_REVISION = 2       # EDS 文件版本号（用于验证设备描述文件）

# ============================================================================
# CANopen 网络配置常量
# ============================================================================
SYNC_TIME = 0.01        # CANopen SYNC 消息发送间隔（秒）
BITRATE = 1000000      # CAN 总线波特率（1Mbps）

# ============================================================================
# 伺服电机配置参数
# ============================================================================
# 用于控制导轨移动的伺服电机参数
servo_config = {
    "nodeid": 0x7E,                    # CANopen 节点 ID（十六进制 0x7E = 十进制 126）
    "control mode": "PROFILED POSITION", # 控制模式：轮廓位置模式
    "acceleration": 11000,              # 加速度（单位取决于驱动器配置）
    "deceleration": 11000,              # 减速度（单位取决于驱动器配置）
    "max velocity": 3750,              # 最大速度（单位取决于驱动器配置）
    "coefficient": 133.3333,            # 位置系数（用于单位转换）
    "direction": 1,                     # 运动方向（1=正向，-1=反向）
    "home speed": 200,                  # 回零速度
    "home offset": 0,                   # 回零偏移量
    "home torque": 1000,                # 回零扭矩限制
}

# ============================================================================
# 固件升级相关常量
# ============================================================================
FIRMWARE_FILE_INDEX = 0x1F50      # 固件文件 SDO 索引（用于上传固件数据）
FIRMWARE_CONTROL_INDEX = 0x1F51   # 固件控制 SDO 索引（用于控制固件升级行为）

# ============================================================================
# 设备识别常量
# ============================================================================
EXPECTED_VENDOR_ID = 18499        # 期望的厂商 ID（十进制，对应十六进制 0x4843）
EXPECTED_PRODUCT_CODE = 0x2495    # 期望的产品代码（P2495）
EXPECTED_VERSION_CODE = 0x000100  # 期望的版本代码

# ============================================================================
# 固件控制值常量
# ============================================================================
SINGLE_BOOT = 0x1      # 单次启动模式（升级后仅启动一次，重启后恢复旧固件）
CONFIRMED = 0x80       # 确认模式（升级后永久保存，重启后使用新固件）
RESET_STATE = "RESET"  # 设备重置状态字符串


def extract_file_revision(file_path):
    """
    从 EDS（电子数据表）文件中提取文件版本号
    
    EDS 文件是 CANopen 设备的描述文件，包含设备的配置信息和对象字典定义。
    此函数用于验证 EDS 文件版本是否与代码兼容。
    
    参数:
        file_path (str): EDS 文件的路径
        
    返回:
        int 或 None: 文件版本号（整数），如果解析失败则返回 None
    """
    # 创建配置解析器实例，允许空值选项
    config = configparser.ConfigParser(allow_no_value=True)

    # 读取 EDS 文件
    config.read(file_path)

    # 从 [FileInfo] 节中提取 FileRevision 字段并转换为整数
    try:
        file_revision = int(config.get("FileInfo", "FileRevision"))
        return file_revision
    except (configparser.NoOptionError, configparser.NoSectionError, ValueError) as e:
        # 如果文件不存在、节不存在或值无法转换为整数，返回 None
        return None


def read_pgm_file(filename):
    """
    读取 PGM（Portable Gray Map）图像文件并返回像素数据
    
    PGM 是一种灰度图像格式，支持二进制（P5）和 ASCII（P2）两种格式。
    此函数用于读取从 ALLCAN-DM 设备获取的图像数据。
    
    参数:
        filename (str): PGM 文件路径
        
    返回:
        list: 像素值列表（每个值为 0-255 的整数）
        
    异常:
        ValueError: 如果文件格式不支持或数据不完整
    """
    with open(filename, "rb") as f:
        # Read magic number (P2 or P5)
        magic_number = f.readline().strip()
        if magic_number == b"P5":
            # Binary format
            binary = True
        elif magic_number == b"P2":
            # ASCII format
            binary = False
        else:
            raise ValueError("Unsupported PGM format or invalid magic number.")

        # Read header information
        width = height = maxval = None
        while True:
            line = f.readline()
            if not line:
                break  # EOF
            line = line.strip()
            if line.startswith(b"#"):
                continue  # Skip comments
            if not width or not height:
                # Read width and height
                dimensions = line.split()
                if len(dimensions) >= 2:
                    width, height = int(dimensions[0]), int(dimensions[1])
                else:
                    # Read the next line if dimensions are split across lines
                    line = f.readline().strip()
                    dimensions += line.split()
                    width, height = int(dimensions[0]), int(dimensions[1])
            elif not maxval:
                # Read maximum gray value
                maxval = int(line)
                break  # Header read complete

        if maxval > 255:
            raise ValueError("Only 8-bit PGM files are supported.")

        # Read image data
        num_pixels = width * height
        if binary:
            # Binary format
            image_data = f.read(num_pixels)
            if len(image_data) != num_pixels:
                raise ValueError("Image data is incomplete.")
            pixels = list(image_data)
        else:
            # ASCII format
            pixel_values = []
            while len(pixel_values) < num_pixels:
                line = f.readline()
                if not line:
                    break
                line = line.strip()
                if line.startswith(b"#") or not line:
                    continue
                pixel_values.extend(line.split())
            if len(pixel_values) != num_pixels:
                raise ValueError("Image data is incomplete.")
            pixels = [int(p) for p in pixel_values]

        return pixels


def calculate_brightness(pixels):
    """
    计算图像的平均亮度值
    
    通过计算所有像素值的平均值来评估图像的整体亮度。
    用于图像质量评估和曝光参数调整。
    
    参数:
        pixels (list): 像素值列表（0-255 的整数）
        
    返回:
        float: 平均亮度值（0.0-255.0）
    """
    return sum(pixels) / len(pixels)


def linear_regression(x_values, y_values):
    """
    对提供的数据执行线性回归分析，返回斜率、截距和 R 平方值
    
    使用最小二乘法拟合一条直线 y = a*x + b，并计算拟合优度。
    常用于分析 LED 功率与图像亮度之间的关系。
    
    参数:
        x_values (list): 自变量数据（例如：PWM 值、LED 功率等）
        y_values (list): 因变量数据（例如：亮度值、测量结果等）
        
    返回:
        tuple: (a, b, R_squared)
            - a (float): 拟合直线的斜率
            - b (float): 拟合直线的截距
            - R_squared (float): 决定系数（0-1），越接近 1 表示拟合越好
            
    异常:
        ValueError: 如果 x 和 y 长度不相等，或分母为零
    """
    n = len(x_values)
    if n != len(y_values):
        raise ValueError("The length of x_values and y_values must be equal.")

    # Calculate means
    mean_x = sum(x_values) / n
    mean_y = sum(y_values) / n

    # Calculate the numerator and denominator for the slope (a)
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(x_values, y_values))
    denominator = sum((x - mean_x) ** 2 for x in x_values)
    if denominator == 0:
        raise ValueError("Denominator for slope calculation is zero.")

    a = numerator / denominator
    b = mean_y - a * mean_x

    # Calculate R-squared
    total_variance = sum((y - mean_y) ** 2 for y in y_values)
    residuals = [y - (a * x + b) for x, y in zip(x_values, y_values)]
    residual_sum_of_squares = sum(res**2 for res in residuals)
    R_squared = (
        1 - residual_sum_of_squares / total_variance if total_variance != 0 else 0
    )

    return a, b, R_squared


def uint64_to_string(value, byteorder="big", encoding="ascii"):
    """
    将 64 位无符号整数转换为字符串
    
    用于将 CANopen 对象字典中存储的字符串数据（通常以 uint64 格式存储）
    转换回可读的字符串格式。
    
    参数:
        value (int): 64 位无符号整数值
        byteorder (str): 字节序，"big"（大端）或 "little"（小端），默认 "big"
        encoding (str): 字符编码，默认 "ascii"
        
    返回:
        str: 解码后的字符串（去除空字符）
    """
    byte_sequence = value.to_bytes(8, byteorder=byteorder)
    string_value = byte_sequence.decode(encoding, errors="ignore").strip("\x00")
    return string_value


class Rail:
    """
    导轨控制类
    
    用于控制扫描系统中的导轨伺服电机，实现相机或扫描头的精确定位。
    基于 CANopen 协议和 CiA 402 标准（伺服驱动器标准）进行控制。
    """
    
    def __init__(self, network):
        """
        初始化导轨控制器
        
        创建 FlowServo 实例并配置伺服电机参数，启动 CANopen SYNC 消息，
        初始化 CiA 402 状态机。
        
        参数:
            network (canopen.Network): CANopen 网络对象
        """
        # 创建 FlowServo 实例（CiA 402 标准伺服驱动器）
        self.frame_servo = FlowServo(
            network, SYNC_TIME, servo_config, eds="./cia402/flowservo.eds"
        )
        # 初始化 CANopen 节点
        self.frame_servo.canopen_init()
        # 配置数字输入控制：启用特殊功能（0x07 = 二进制 0111，启用多个功能）
        self.frame_servo.canopen_node.sdo["digital input control"][
            "special function enable"
        ].raw = 0x07
        # 启动 CANopen SYNC 消息（用于同步所有节点）
        network.sync.start(SYNC_TIME)
        # 初始化 CiA 402 状态机（使能伺服驱动器）
        self.frame_servo.init_402()
        # 保存伺服配置参数
        self.servo_config = servo_config

    def check_rail_position(self, value):
        """
        验证导轨位置参数的有效性
        
        检查位置值是否为整数，并在有效范围内（0-2000mm）。
        
        参数:
            value: 要验证的位置值
            
        返回:
            int: 验证后的整数位置值
            
        异常:
            ValueError: 如果值不是整数或超出有效范围
        """
        try:
            i_value = int(value)
        except ValueError:
            raise ValueError(f"rail_position must be an integer. Received '{value}'.")
        if i_value < 0 or i_value > 2000:
            raise ValueError(
                f"rail_position must be between 0 and 2000. Received {i_value}."
            )
        return i_value

    def is_fault(self) -> bool:
        """
        检查伺服驱动器是否处于故障状态
        
        返回:
            bool: True 表示有故障，False 表示正常
        """
        return self.frame_servo.is_fault()

    def frame_reset(self) -> bool:
        """
        执行导轨回零操作
        
        使用回零开关（home switch）将导轨移动到零点位置，
        然后使能伺服驱动器。
        
        返回:
            bool: True 表示回零成功且无故障，False 表示失败
        """
        logger.info("Frame reset thread start.")
        # 使用回零开关进行回零（方法 21：正向回零到开关）
        self.frame_servo.home_reset_of_home_switch_21()
        logger.info("Frame reset thread finish.")
        # 使能伺服驱动器
        self.frame_servo.enable()
        # 返回是否无故障
        return not self.is_fault()

    def frame_move(self, position_mm) -> bool:
        """
        移动导轨到指定位置
        
        使用轮廓位置模式（Profile Position Mode）进行精确定位。
        位置值会被限制在 0-2000mm 范围内。
        
        参数:
            position_mm (float): 目标位置（毫米）
            
        返回:
            bool: 总是返回 True（表示命令已发送）
        """
        logger.trace("Frame move thread start.")
        # 限制位置范围在 0-2000mm
        if position_mm < 0:
            position_mm = 0
        if position_mm > 2000:
            position_mm = 2000
        # 保存目标位置到驱动器
        self.frame_servo.save_pp_mode_target_position(position_mm)
        # 执行位置移动
        self.frame_servo.pp_mode_move()
        logger.trace("Frame move thread finish.")
        return True


def check_eds_filename(eds_filename):
    """
    检查并验证 EDS 文件
    
    验证文件是否存在，并检查文件版本是否与代码兼容。
    如果文件不存在或版本不匹配，将抛出异常。
    
    参数:
        eds_filename (str): EDS 文件路径
        
    异常:
        FileNotFoundError: 如果文件不存在
        RuntimeError: 如果无法解析版本号或版本不匹配
    """
    if not os.path.isfile(eds_filename):
        logger.error(f"EDS file '{eds_filename}' does not exist.")
        raise FileNotFoundError(f"EDS file '{eds_filename}' not found.")

    # 提取文件版本号
    file_revision = extract_file_revision(eds_filename)

    if file_revision is None:
        raise RuntimeError(
            f"Could not parse File Revision on EDS file '{eds_filename}'."
        )

    # 检查版本是否匹配
    if file_revision != EDS_REVISION:
        raise RuntimeError(
            f"Wrong File Revision on EDS file '{file_revision}'.  Must be {EDS_REVISION}"
        )

    logger.info(f"EDS FileRevision: {file_revision}")


def send_reset_node(network: canopen.Network, node_id):
    """
    发送 CANopen NMT（网络管理）重置消息到指定节点
    
    通过发送 NMT 重置命令（COB-ID 0x000，数据 [0x81, node_id]）
    来重置指定的 CANopen 节点。
    
    参数:
        network (canopen.Network): CANopen 网络对象
        node_id (int): 要重置的节点 ID
    """
    # 0x000 是 NMT COB-ID，0x81 是重置命令，node_id 是目标节点
    network.send_message(0x000, [0x81, node_id])


def check_if_node_exists(network: canopen.Network, node_id, eds_filename):
    """
    检查指定节点是否存在于 CANopen 网络中
    
    通过尝试添加节点并等待其启动来验证节点是否存在。
    如果节点在 9 秒内启动成功，则认为节点存在。
    
    参数:
        network (canopen.Network): CANopen 网络对象
        node_id (int): 要检查的节点 ID
        eds_filename (str): 节点的 EDS 文件路径
        
    返回:
        bool: True 表示节点存在且响应正常，False 表示节点不存在或超时
    """
    # 临时添加节点到网络
    node = network.add_node(node_id, eds_filename)
    # 发送重置命令
    network.send_message(0x000, [0x81, node_id])
    t0 = time.time()
    # 等待节点启动（最多等待 10 秒）
    node.nmt.wait_for_bootup(10)
    # 从网络中移除临时节点
    del network.nodes[node_id]
    # 如果启动时间小于 9 秒，认为节点存在
    return time.time() - t0 < 9


class AllcanDm:
    """
    ALLCAN-DM 数据矩阵扫描设备控制类
    
    提供与 ALLCAN-DM 设备通信的完整接口，包括：
    - 设备初始化和配置
    - 传感器参数设置（阈值、曝光、LED 等）
    - TPDO 数据读取和回调处理
    - 图像获取和保存
    - 固件升级（OTA）
    - 设备识别和状态查询
    """
    
    def __init__(
        self, network: canopen.Network, args, force_reset=True, bare_minimum=False
    ):
        """
        初始化 ALLCAN-DM 设备实例
        
        连接到 CANopen 网络中的设备，验证设备类型，配置参数，并获取设备信息。
        
        参数:
            network (canopen.Network): CANopen 网络对象
            args: 配置参数对象或字典，包含 node_id 和 eds_filename
            force_reset (bool): 是否强制重置设备，默认 True
            bare_minimum (bool): 是否使用最小初始化（跳过配置），默认 False
            
        异常:
            RuntimeError: 如果节点无响应或不是 ALLCAN-DM 设备
        """
        self.network = network
        self.args = args
        self.bare_minimum = bare_minimum  # 是否跳过配置步骤

        # 支持 args 为字典或对象两种格式
        if type(args) is dict:
            self.node_id = args["node_id"]
            self.eds_filename = args["eds_filename"]
        else:
            self.node_id = args.node_id
            self.eds_filename = args.eds_filename

        logger.trace(
            f"Creating dm using node id {self.node_id} and eds {self.eds_filename}"
        )

        # 将节点添加到 CANopen 网络
        self.node = self.network.add_node(self.node_id, self.eds_filename)
        
        # 检查节点是否在线并响应
        if not self.node_is_up():
            logger.exception(f"Node {self.node_id} is not answering")
            raise RuntimeError(f"Node {self.node_id} is not answering")

        # 验证设备是否为 ALLCAN-DM 设备
        if not self.is_allcan_dm():
            raise f"Node {self.node_id} is not an ALLCAN-DM"

        # 如果不是最小初始化模式，则配置设备参数
        if not self.bare_minimum:
            self.config_dm()

        # 如果需要，重置设备
        if force_reset:
            self.reset()
            
        # 获取设备标识信息
        self.id = self.get_id()
        self.version_code = self.id["version_code"]
        
        # 解析版本号：版本代码格式为 0xMMmmpp（主版本.次版本.补丁版本）
        self.major = (self.version_code >> 16) & 0xFF  # 高 8 位：主版本
        self.minor = (self.version_code >> 8) & 0xFF   # 中 8 位：次版本
        self.patch = self.version_code & 0xFF          # 低 8 位：补丁版本
        
        # 格式化版本字符串
        self.version = f"0x{self.version_code:06x} ({self.major:02}.{self.minor:02}.{self.patch:02})"
        self.serial_number = self.id["serial_number"]
        
        logger.info(
            f"ALLCAN  DM at node {self.node_id} version: {self.version}  S/N: 0x{self.serial_number:x}"
        )
        # if (
        #     REV_MAJOR != self.major
        #     or REV_MINOR != self.minor
        #     or REV_PATCH_MIN > self.patch
        # ):
        #     current_version = f"{self.major}.{self.minor}.{self.patch}"
        #     required_version = f"{REV_MAJOR}.{REV_MINOR}.{REV_PATCH_MIN}"
        #     message = (
        #         f"Incompatible ALLCAN-DM version detected (version_code={self.version_code:08x}). "
        #         f"Current ALLCAN-DM version: {current_version}. "
        #         f"Required ALLCAN-DM version: {required_version} (patch level at least {REV_PATCH_MIN})."
        #     )
        #     logger.error(message)
        #     raise ValueError(message)

    def reset(self):
        """
        重置设备并等待其重新启动
        
        将设备状态设置为 RESET，等待设备重新启动，然后重新配置设备。
        用于恢复设备到初始状态或应用新配置。
        
        返回:
            bool: True 表示重置成功，False 表示重置失败或超时
        """
        # 发送重置命令
        self.node.nmt.state = "RESET"
        t0 = time.time()
        try:
            # 等待设备启动（最多 10 秒）
            self.node.nmt.wait_for_bootup(10)
            time.sleep(3)  # 额外等待 3 秒确保设备完全启动
            # 如果不是最小模式，则重新配置设备（现在config_dm支持字典和对象两种格式）
            if not self.bare_minimum:
                self.config_dm()
                time.sleep(3)
        except:
            return False
        # 验证设备是否正常响应（读取厂商 ID）
        try:
            vendor_id = self.node.sdo[0x1018][1].raw
            time.sleep(1)
        except:
            return False
        return True

    def change_node_id(self, new_node_id, save=False):
        """
        更改设备的 CANopen 节点 ID
        
        使用 LSS（Layer Setting Services）协议更改设备的节点 ID。
        这是一个高级操作，需要设备支持 LSS 功能。
        
        参数:
            new_node_id (int): 新的节点 ID
            save (bool): 是否永久保存更改（True=保存到非易失性存储器，False=仅临时更改）
            
        异常:
            RuntimeError: 如果 LSS 选择失败或设备验证失败
        """
        old_node_id = self.node_id

        # 获取设备标识信息（用于 LSS 选择性选择）
        node_data = self.get_id()
        # 使用 LSS 选择性选择模式，通过设备特征选择目标设备
        success = self.network.lss.send_switch_state_selective(
            node_data["vendor_id"],
            node_data["product_code"],
            node_data["version_code"],
            node_data["serial_number"],
        )
        if not success:
            raise "Failed to select node via LSS"

        # 查询当前节点 ID（确认选择成功）
        old_node_id = self.network.lss.inquire_node_id()
        # 配置新的节点 ID
        self.network.lss.configure_node_id(new_node_id)
        logger.info(f"Changed node ID from {old_node_id} to {new_node_id}")
        time.sleep(0.2)

        # 如果需要永久保存，写入非易失性存储器
        if save:
            logger.trace("Saving node ID change")
            self.network.lss.store_configuration()
            time.sleep(0.5)

        # 退出 LSS 配置模式，返回等待状态
        self.network.lss.send_switch_state_global(self.network.lss.WAITING_STATE)
        time.sleep(0.2)
        
        # 重置通信（使用旧节点 ID，因为设备还未更新）
        logger.info(f"ALLCAN-DM at node id {self.node_id} Reset communication")
        self.node.nmt.state = "RESET COMMUNICATION"
        time.sleep(6)  # 等待设备使用新节点 ID 重新启动
        
        # 从网络中移除旧节点，添加新节点
        logger.trace(f"Remove old node_id={self.node_id}")
        del self.network.nodes[self.node_id]
        logger.trace(f"Add new node_id={new_node_id}")
        self.node_id = new_node_id
        self.node = self.network.add_node(self.node_id, self.eds_filename)
        
        # 验证新节点是否为 ALLCAN-DM 设备
        logger.trace(f"check if new_node_id={self.node_id} it is allcan_dm")
        if not self.is_allcan_dm():
            raise f"Node {self.node_id} is not an ALLCAN-DM"
            
        # 记录更改结果
        if save:
            logger.info(
                f"ALLCAN-DM changed from node {old_node_id} to node {self.node_id} - it will keepp at {self.node_id} after reset"
            )
        else:
            logger.info(
                f"ALLCAN-DM changed from node {old_node_id} to node {self.node_id} - it will revert to {old_node_id} after reset"
            )

    def node_is_up(self):
        """
        检查节点是否在线并响应
        
        通过尝试读取设备标识对象（0x1018）来验证节点是否在线。
        
        返回:
            bool: True 表示节点在线，False 表示节点无响应
        """
        logger.trace(f"Checking if {self.node_id}  is up")
        try:
            # 尝试读取厂商 ID（0x1018[1]）来验证节点响应
            self.node.sdo[0x1018][1].raw
        except:
            return False
        return True

    def get_crc32_checksum(self, data):
        """
        计算数据的 CRC32 校验和
        
        用于固件升级时验证数据完整性。
        
        参数:
            data (bytes): 要计算校验和的数据
            
        返回:
            int: 32 位 CRC32 校验和
        """
        return zlib.crc32(data) & 0xFFFFFFFF

    def prepare_firmware_package(self, filename):
        """
        准备固件升级包
        
        读取固件文件，添加文件大小和 CRC32 校验和头部信息。
        固件包格式：[4字节大小][4字节CRC32][固件数据]
        
        参数:
            filename (str): 固件文件路径
            
        返回:
            bytes: 打包后的固件数据（包含头部和固件内容）
        """
        with open(filename, "rb") as f:
            firmware_data = f.read()
        # 打包文件大小（小端序，4 字节无符号整数）
        packed_size = struct.pack("<I", len(firmware_data))
        # 打包 CRC32 校验和（小端序，4 字节无符号整数）
        packed_crc32 = struct.pack("<I", self.get_crc32_checksum(firmware_data))
        # 返回：大小 + 校验和 + 固件数据
        return packed_size + packed_crc32 + firmware_data

    def send_firmware(self, filename):
        """
        发送固件文件到设备
        
        将准备好的固件包通过 SDO 写入到设备的固件文件索引。
        
        参数:
            filename (str): 固件文件路径
        """
        firmware_data = self.prepare_firmware_package(filename)
        # 使用 SDO 块传输模式写入固件数据
        with self.node.sdo[FIRMWARE_FILE_INDEX][1].open(
            "wb", size=len(firmware_data), block_transfer=False
        ) as outfile:
            outfile.write(firmware_data)

    def ota(self, filename, mode):
        """
        执行固件空中升级（Over-The-Air Update）
        
        上传固件文件到设备，设置启动模式，然后重启设备。
        
        参数:
            filename (str): 固件文件路径
            mode (str): 启动模式，"single"=单次启动（重启后恢复旧固件），
                       "confirmed"=确认模式（永久使用新固件）
        """
        # 读取当前设备信息（可选，用于验证）
        vendor_id = self.node.sdo[0x1018][1].raw
        product_code = self.node.sdo[0x1018][2].raw
        version_code = self.node.sdo[0x1018][3].raw

        # 发送固件文件并测量传输速度
        start_time = time.time()
        self.send_firmware(filename)
        elapsed_time = time.time() - start_time
        file_size = os.path.getsize(filename)
        print(f"File sent - {file_size} bytes, {file_size // elapsed_time} bytes/s")

        # 设置固件控制值：单次启动或确认模式
        firmware_control_value = SINGLE_BOOT if mode == "single" else CONFIRMED
        self.node.sdo[FIRMWARE_CONTROL_INDEX][1].raw = firmware_control_value
        print(f"Restarting with new firmware as {mode} boot")
        # 重置设备以应用新固件
        self.reset()

    def read_pgm_image(self, filename, already_requested, use_block_transfer):
        """
        从设备读取图像并保存为 PGM 和 PNG 格式
        
        请求设备捕获图像，等待图像准备完成，然后下载图像数据。
        图像会同时保存为 PGM（原始格式）和 PNG（便于查看）两种格式。
        
        参数:
            filename (str): 保存图像的文件路径（将自动生成 .pgm 和 .png 文件）
            already_requested (bool): 图像是否已经请求（True=跳过请求步骤）
            use_block_transfer (bool): 是否使用 SDO 块传输模式（True=更快但需要设备支持）
            
        异常:
            RuntimeError: 如果等待图像超时（超过 5 秒）
        """
        # 如果图像还未请求，发送立即读取命令
        if not already_requested:
            self.node.sdo["Get Image"]["Save in buffer"].raw = 0  ## read immediately
        
        # 等待图像准备完成（轮询图像大小）
        image_size_bytes = 0
        t0 = time.time()
        while image_size_bytes == 0:
            time.sleep(0.1)
            image_size_bytes = self.node.sdo["Get Image"]["Image size bytes"].raw
            if time.time() - t0 > 5:
                raise RuntimeError("Timeout while waiting for the image")

        # 读取图像尺寸
        image_w = self.node.sdo["Get Image"]["Image Width"].raw
        image_h = self.node.sdo["Get Image"]["Image Height"].raw

        num_pixels = image_w * image_h

        logger.info(
            f"ALLCAN DM nod_id {self.node_id} Image requested (PGM) - {image_size_bytes} bytes, {image_w} W x {image_h} H , block transfer? {use_block_transfer}"
        )
        
        # 下载图像数据并测量传输速度
        t0 = time.time()
        with self.node.sdo["Get Image"]["Image Data"].open(
            "rb", block_transfer=use_block_transfer
        ) as infile:
            image_data = infile.read()
        t1 = time.time()

        dt = t1 - t0
        logger.info(
            f"ALLCAN DM nod_id {self.node_id} Total time = {dt:.2f}s, Data rate = {image_size_bytes / dt:.2f} bytes/s"
        )

        # 保存为 PGM 格式（Portable Gray Map，二进制格式）
        with open(filename, "wb") as pgm_file:
            # 写入 PGM 文件头
            pgm_file.write(b"P5\n")  # PGM 二进制格式标识
            pgm_file.write(f"{image_w} {image_h}\n".encode())  # 宽度和高度
            pgm_file.write(b"255\n")  # 最大像素值（8 位灰度）
            # 写入图像数据
            pgm_file.write(image_data)

        # 将图像数据转换为 numpy 数组并保存为 PNG 格式（便于查看）
        image_array = np.frombuffer(image_data, dtype=np.uint8).reshape(
            (image_h, image_w)
        )
        cv2.imwrite(filename.replace(".pgm", ".png"), image_array)

    def is_allcan_dm(self):
        """
        检查设备是否为 ALLCAN-DM 设备
        
        通过读取设备标识对象（0x1018）中的厂商 ID 和产品代码来验证设备类型。
        
        返回:
            bool: True 表示是 ALLCAN-DM 设备，False 表示不是
        """
        vendor_id = self.node.sdo[0x1018][1].raw      # 厂商 ID（0x4843 = HC）
        product_code = self.node.sdo[0x1018][2].raw   # 产品代码（0x2495 = P2495）
        return product_code == 0x2495 and vendor_id == 0x4843

    def get_id(self):
        """
        获取设备的完整标识信息
        
        读取设备标识对象（0x1018）中的所有字段，包括厂商 ID、产品代码、
        版本代码和序列号。
        
        返回:
            dict: 包含以下键的字典：
                - is_allcan_dm (bool): 是否为 ALLCAN-DM 设备
                - vendor_id (int): 厂商 ID
                - product_code (int): 产品代码
                - version_code (int): 版本代码
                - serial_number (int): 序列号
        """
        vendor_id = self.node.sdo[0x1018][1].raw      # 厂商 ID
        product_code = self.node.sdo[0x1018][2].raw   # 产品代码
        version_code = self.node.sdo[0x1018][3].raw   # 版本代码
        serial_number = self.node.sdo[0x1018][4].raw  # 序列号
        is_allcan_dm = self.is_allcan_dm()
        return {
            "is_allcan_dm": is_allcan_dm,
            "vendor_id": vendor_id,
            "product_code": product_code,
            "version_code": version_code,
            "serial_number": serial_number,
        }

    def print_dm_id(self):
        vendor_id = self.node.sdo[0x1018][1].raw
        product_code = self.node.sdo[0x1018][2].raw
        version_code = self.node.sdo[0x1018][3].raw
        serial_number = self.node.sdo[0x1018][4].raw
        is_allcan_dm = self.is_allcan_dm()

        if is_allcan_dm:
            major = (version_code >> 16) & 0xFF
            minor = (version_code >> 8) & 0xFF
            patch = version_code & 0xFF

            print(f"ALLCAN-DM:")
            print(f"Vendor ID: 0x{vendor_id:x}")
            print(f"Product Code: 0x{product_code:x}")
            print(
                f"Version Code: 0x{version_code:06x} ({major:02}.{minor:02}.{patch:02})"
            )
            print(f"Serial Number: 0x{serial_number:x}")
        else:
            print(f"It is **NOT** ALLCAN-DM:")
            if vendor_id != 0x4843:
                print(
                    f"Vendor ID does not match - it is not an HC product (found 0x{vendor_id:x})"
                )
            if product_code != 0x2495:
                print(
                    f"Product Code does not match: found 0x{product_code:x}, expected 0x2495 (P2495)"
                )

        return {
            "is_allcan_dm": is_allcan_dm,
            "vendor_id": vendor_id,
            "product_code": product_code,
            "version_code": version_code,
            "serial_number": serial_number,
        }

    def set_led(self, led):
        """
        设置 LED 功率
        
        参数:
            led (int): LED 功率值（通常范围 20-24）
        """
        self.node.sdo["Sensor configuration"]["LED power control"].raw = led

    def get_led(self):
        """
        获取当前 LED 功率设置
        
        返回:
            int: LED 功率值
        """
        return self.node.sdo["Sensor configuration"]["LED power control"].raw

    def get_config_dm(self):
        """
        获取设备的当前配置参数
        
        读取设备对象字典中的所有传感器配置参数。
        
        返回:
            dict: 包含所有配置参数的字典：
                - dm_size: 数据矩阵类型（单元格数）
                - dm_size_mm: 数据矩阵尺寸（毫米）
                - threshold: 卷积阈值
                - exposure: 曝光时间（微秒）
                - nominal_distance_mm: 标称距离（毫米）
                - led: LED 功率
                - ignore_vl53: 是否忽略 VL53 传感器
                - operation_mode: 操作模式
                - datamatrix_dense_offset: 密集模式垂直偏移
                - broadcast: 图像广播设置
        """
        ret = {}
        sensor_config = self.node.sdo["Sensor configuration"]
        ret["dm_size"] = sensor_config["Datamatrix type"].raw
        ret["dm_size_mm"] = sensor_config["Datamatrix size mmx10"].raw
        ret["threshold"] = sensor_config["Convolution threshold"].raw
        ret["exposure"] = sensor_config["Exposure"].raw
        ret["nominal_distance_mm"] = sensor_config["Nominal distance mm"].raw
        ret["led"] = sensor_config["LED power control"].raw
        ret["ignore_vl53"] = sensor_config["Ignore VL53"].raw
        ret["operation_mode"] = sensor_config["Operation Mode"].raw
        ret["datamatrix_dense_offset"] = sensor_config["Dense Mode Vertical Offset"].raw
        ret["broadcast"] = self.node.sdo["TCPIP"]["broadcast image"].raw

        return ret

    def ip_to_hex(self, data):
        """
        将 IP 地址字符串转换为字节序列
        
        将点分十进制 IP 地址（如 "192.168.1.1"）转换为 4 字节的字节序列。
        字节顺序为反向（小端序），例如 "192.168.1.1" -> b'\x01\x01\xa8\xc0'
        
        参数:
            data (str): IP 地址字符串（如 "192.168.1.1"）
            
        返回:
            bytes: 4 字节的 IP 地址字节序列
        """
        return bytes(int(part) for part in reversed(data.split('.')))

    def config_dm(self, print_config=True):
        """
        配置 ALLCAN-DM 设备的所有传感器参数
        
        从 args 对象中读取配置参数（如果存在），否则使用默认值。
        配置包括：阈值、LED 功率、曝光时间、数据矩阵尺寸、距离、传输模式等。
        配置完成后会保存到设备的非易失性存储器。
        
        参数:
            print_config (bool): 是否打印配置参数，默认 True
        """
        # 辅助函数：安全地从args（字典或对象）获取值
        def get_arg(key, default=None):
            if type(self.args) is dict:
                return self.args.get(key, default)
            else:
                return getattr(self.args, key, default)
        
        eds_filename = self.eds_filename  # 使用已提取的eds_filename
        
        # 读取配置参数，如果不存在则使用默认值
        # 卷积阈值：用于图像处理的阈值，范围通常为 1900-2500
        threshold = get_arg("threshold", 2350)
        # LED 功率：控制照明强度，范围通常为 20-24
        led = get_arg("led", 10)

        # 曝光时间：图像传感器曝光时间（微秒）
        exposure = get_arg("exposure", 300)

        # 数据矩阵尺寸（毫米）：目标数据矩阵的边长
        dm_size_mm = get_arg("dm_size_mm", 23)

        # 数据矩阵类型：数据矩阵的单元格数量（如 16x16）
        dm_size = get_arg("dm_size", 16)

        # 标称距离（毫米）：镜头到目标的标称距离
        nominal_distance_mm = get_arg("nominal_distance", 100)

        # 图像广播：是否通过 UDP 广播图像（端口 1265）
        broadcast = get_arg("broadcast", 0)

        # 忽略 VL53：是否忽略距离传感器，使用标称距离
        ignore_vl53 = get_arg("ignore_vl53", 0)

        # 操作模式：0=单数据矩阵，1=密集数据矩阵，2=一维条码
        operation_mode = get_arg("operation_mode", 0)

        # 密集模式垂直偏移：密集模式下的 Y 轴偏移量
        datamatrix_dense_offset = get_arg("datamatrix_dense_offset", 0)

        # 解码最大时间（毫秒）：解码算法的最大执行时间
        decode_max_time_ms = get_arg("decode_max_time_ms", 10)

        # 增益：图像传感器增益
        gain = get_arg("gain", 1)

        # 快速屏障（毫米）：FAST 角点检测的屏障参数
        barrier = get_arg("barrier", 40)

        # 快速步长（毫米）：FAST 算法的步长参数
        step = get_arg("step", 1)

        # DBSCAN 算法参数：聚类算法的邻域半径（毫米）
        epsilon = get_arg("epsilon", 25)

        # DBSCAN 最小点数：形成聚类所需的最小点数
        minpoints = get_arg("minpoints", 2)

        # 传输类型：0=CANopen，1=TCP/IP，2=TCP 测试，3=UDP 测试
        trans_type = get_arg("trans_type", 1)

        # TCP/IP 目标 IP 地址
        target_ip = get_arg("target_ip", "")

        # UDP 目标端口
        target_udp_port = get_arg("target_udp_port", None)

        if print_config:
            print("Arguments:")
            print(f"\tConvolution Threshold: {threshold}")
            print(f"\tLED: {led}")
            print(f"\tDatamatrix size: {dm_size_mm} mm")
            print(f"\tDatamatrix type (# cells): {dm_size}x{dm_size}")
            print(f"\tExposure: {exposure} us")
            print(f"\tNominal distance: {nominal_distance_mm} mm")
            print(f"\tImage Broadcast: {broadcast}")
            print(f"\tIgnore VL53: {ignore_vl53}")
            print(f"\tMode of Operation: {operation_mode}")
            print(f"\ty-offset (Dense mode): {datamatrix_dense_offset}")
            print(f"\tDecode Max time: {decode_max_time_ms} ms")
            print(f"\tGain: {gain}")
            print(f"\tBarrier: {barrier} mm")
            print(f"\tStep: {step} mm")
            print(f"\tEpsilon: {epsilon} mm")
            print(f"\tMin Points: {minpoints}")
            print(f"\tTransmission type: {trans_type} (0=CANOPEN, 1=TCP/IP)")
            print(f"\tTarget IP: {target_ip}")
            print(f"\tTarget UDP Port: {target_udp_port}")



        # 将配置参数写入设备对象字典
        try:
            # TCP/IP 相关配置
            self.node.sdo["TCPIP"]["broadcast image"].raw = broadcast
            self.node.sdo["TCPIP"]["Target IP"].raw = self.ip_to_hex(target_ip)
            self.node.sdo["TCPIP"]["Target UDP Port"].raw = target_udp_port
            self.node.sdo["Transmission Type"].raw = trans_type
            
            # 传感器配置
            sensor_config = self.node.sdo["Sensor configuration"]
            sensor_config["Datamatrix type"].raw = dm_size
            sensor_config["Datamatrix size mmx10"].raw = dm_size_mm
            sensor_config["Convolution threshold"].raw = threshold
            sensor_config["Exposure"].raw = exposure
            sensor_config["Nominal distance mm"].raw = nominal_distance_mm
            sensor_config["LED power control"].raw = led
            sensor_config["Ignore VL53"].raw = ignore_vl53
            sensor_config["Operation Mode"].raw = operation_mode
            sensor_config["Dense Mode Vertical Offset"].raw = datamatrix_dense_offset
            sensor_config["Decode Max time"].raw = decode_max_time_ms
            sensor_config["Gain"].raw = gain
            sensor_config["FastBarrier"].raw = barrier
            sensor_config["FastStep"].raw = step
            sensor_config["DBSCAN Epsilon"].raw = epsilon
            sensor_config["DBSCAN Minpoints"].raw = minpoints
        except Exception as e:
            logger.error(f"Failed to set sensor configuration: {e}")

        time.sleep(1)  # 等待配置生效

        # 清除所有 TPDO 配置（在配置模式下需要）
        current_state = self.node.nmt.state
        self.node.nmt.state = "PRE-OPERATIONAL"  # 进入预操作状态以修改 TPDO
        self.node.tpdo.read()  # 读取当前 TPDO 配置

        # 清除并禁用所有 TPDO（TPDO1-4）
        for i in range(1, 5):
            self.node.tpdo[i].clear()
            self.node.tpdo[i].enabled = False

        self.node.tpdo.save()  # 保存 TPDO 配置
        time.sleep(0.1)

        # 恢复之前的节点状态
        self.node.nmt.state = current_state
        
        # 保存配置到非易失性存储器（0x65766173 = "save" 的 ASCII 码，小端序）
        self.node.sdo[0x1010][0x01].raw = 0x65766173

    def get_dm_reading_sdo(self):
        """
        通过 SDO 读取当前传感器输出数据
        
        直接通过 SDO（服务数据对象）读取传感器的最新输出数据。
        与 TPDO 不同，这是同步读取方式，每次调用都会读取当前值。
        
        返回:
            dict: 包含传感器输出数据的字典：
                - x_px (int): X 位置（像素）
                - y_px (int): Y 位置（像素）
                - x_mm (float): X 位置（毫米）
                - y_mm (float): Y 位置（毫米）
                - angle (float): 角度（度）
                - label (int): 编码字符串（uint64）
                - distance (int): 距离（毫米）
                - status (int): 状态字节
        """
        ret = {}
        ret["x_px"] = self.node.sdo["Sensor output"]["Posx px"].raw
        ret["y_px"] = self.node.sdo["Sensor output"]["Posy px"].raw
        ret["x_mm"] = self.node.sdo["Sensor output"]["Posx mm x10"].raw / 10  # 从 0.1mm 转换为 mm
        ret["y_mm"] = self.node.sdo["Sensor output"]["Posy mm x10"].raw / 10  # 从 0.1mm 转换为 mm
        ret["angle"] = self.node.sdo["Sensor output"]["Angle fine"].raw / 100  # 从 0.01 度转换为度
        ret["label"] = self.node.sdo["Sensor output"]["Encoded string"].raw
        ret["distance"] = self.node.sdo["Sensor output"]["Distance mm"].raw
        ret["status"] = self.node.sdo["Sensor output"]["Status"].raw

        return ret

    def start_tpdo_readings_no_callback(self):
        self.next_data = None
        self.tpdo_next_state = None
        self.data = []

        original_state = self.node.nmt.state
        self.node.nmt.state = "PRE-OPERATIONAL"
        time.sleep(0.1)

        self.node.tpdo.read()
        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].clear()

        # TPDO1
        self.node.tpdo[1].add_variable("Sensor output", "Status")
        self.node.tpdo[1].add_variable("Sensor output", "Posx px")
        self.node.tpdo[1].add_variable("Sensor output", "Posy px")
        self.node.tpdo[1].add_variable("Sensor output", "Angle fine")

        # TPDO2：字符串前 8 字节
        self.node.tpdo[2].add_variable("Sensor output", "Encoded string 0-7")

        # TPDO3：Capture Timestamp
        self.node.tpdo[3].add_variable("Sensor output", "Capture Timestamp")

        # TPDO4：解码时间
        self.node.tpdo[4].add_variable("Sensor output", "Computation Time ms")
        self.node.tpdo[4].add_variable("Sensor output", "Age ms")
        self.node.tpdo[4].add_variable("Sensor output", "Decode complete timestamp")

        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].trans_type = 0xFE
            self.node.tpdo[tpdo_num].enabled = True

        self.node.tpdo.save()
        self.node.nmt.state = original_state

    def add_tpdo_callback(self, tpdo_num, callback):
        self.node.tpdo[tpdo_num].add_callback(partial(callback))

    def start_tpdo_reading_for_corner_test(self):
        self.next_data = None
        self.tpdo_next_state = None
        self.data = []

        original_state = self.node.nmt.state
        self.node.nmt.state = "PRE-OPERATIONAL"
        time.sleep(0.1)
        self.node.tpdo.read()
        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].clear()

        self.node.tpdo[1].add_variable("Sensor output", "Status")  # 1 bytes
        self.node.tpdo[1].add_variable("Sensor output", "Posx px")  # 2 bytes
        self.node.tpdo[1].add_variable("Sensor output", "Posy px")  # 2 bytes
        self.node.tpdo[1].add_variable("Sensor output", "Angle fine")  # 2 bytes

        self.node.tpdo[2].add_variable("Sensor output", "FAST Point Count")
        self.node.tpdo[2].add_variable("Sensor output", "NMS Point Count")
        # self.node.tpdo[3].add_variable("Sensor output", "Encoded string 8-15")
        self.node.tpdo[3].add_variable("Sensor output", "Capture Timestamp")  
        # self.node.tpdo[4].add_variable("Sensor output", "Posx mm x10")  # 2 bytes
        # self.node.tpdo[4].add_variable("Sensor output", "Posy mm x10")  # 2 bytes
        # self.node.tpdo[4].add_variable("Sensor output", "Distance mm")  # 2 bytes
        # self.node.tpdo[4].add_variable("Sensor output", "Age ms")  # 1 bytes
        self.node.tpdo[4].add_variable("Sensor output", "Computation Time ms") 
        self.node.tpdo[4].add_variable("Sensor output", "Age ms")
        self.node.tpdo[4].add_variable("Sensor output", "Decode complete timestamp") # 4 bytes

        

        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].trans_type = 0xFF
            self.node.tpdo[tpdo_num].enabled = True

        # Save new configuration (node must be in pre-operational)
        self.node.tpdo.save()
        self.node.nmt.state = original_state

    def start_tpdo_readings(self, rail: Rail, type=1):
        """
        启动 TPDO（传输过程数据对象）读取，配置回调函数
        
        TPDO 是 CANopen 协议中用于周期性传输过程数据的机制。
        此方法配置 4 个 TPDO，分别传输不同的传感器数据：
        - TPDO1: 状态、位置（mm）、角度
        - TPDO2: 编码字符串（前 8 字节）
        - TPDO3: 捕获时间戳
        - TPDO4: 计算时间、年龄、解码完成时间戳
        
        数据通过状态机顺序处理：TPDO1 -> TPDO2 -> TPDO3 -> TPDO4
        
        参数:
            rail (Rail): 导轨对象，用于获取导轨位置和速度信息
            type (int): TPDO 传输类型，1=同步传输（每个 SYNC 消息传输一次）
        """
        self.rail = rail
        self.next_data = None      # 当前正在处理的数据包
        self.tpdo_next_state = None # TPDO 状态机状态（1,2,3,4 或 0）
        self.data = []             # 存储完整的数据包列表

        # 进入预操作状态以修改 TPDO 配置
        original_state = self.node.nmt.state
        self.node.nmt.state = "PRE-OPERATIONAL"
        time.sleep(0.1)

        # 读取当前 TPDO 配置
        self.node.tpdo.read()
        # 清除所有 TPDO 的变量配置
        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].clear()

        # 配置 TPDO1：状态和位置信息（8 字节）
        self.node.tpdo[1].add_variable("Sensor output", "Status")        # 1 字节：状态
        self.node.tpdo[1].add_variable("Sensor output", "Posx mm x10")  # 2 字节：X 位置（0.1mm 单位）
        self.node.tpdo[1].add_variable("Sensor output", "Posy mm x10")  # 2 字节：Y 位置（0.1mm 单位）
        self.node.tpdo[1].add_variable("Sensor output", "Angle fine")   # 2 字节：角度（0.01 度单位）

        # 配置 TPDO2：编码字符串前 8 字节（8 字节）
        self.node.tpdo[2].add_variable("Sensor output", "Encoded string 0-7")

        # 配置 TPDO3：捕获时间戳（4 字节）
        self.node.tpdo[3].add_variable("Sensor output", "Capture Timestamp")

        # 配置 TPDO4：解码时间和时间戳（7 字节）
        self.node.tpdo[4].add_variable("Sensor output", "Computation Time ms")      # 2 字节：计算时间
        self.node.tpdo[4].add_variable("Sensor output", "Age ms")                   # 1 字节：数据年龄
        self.node.tpdo[4].add_variable("Sensor output", "Decode complete timestamp") # 4 字节：解码完成时间戳

        # 设置所有 TPDO 的传输类型并启用
        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].trans_type = type  # 传输类型
            self.node.tpdo[tpdo_num].enabled = True      # 启用 TPDO

        # 保存 TPDO 配置
        self.node.tpdo.save()

        # 注册回调函数：当收到对应的 TPDO 消息时自动调用
        self.node.tpdo[1].add_callback(partial(self.read_dm_tpdo_1))
        self.node.tpdo[2].add_callback(partial(self.read_dm_tpdo_2))
        self.node.tpdo[3].add_callback(partial(self.read_dm_tpdo_3))
        self.node.tpdo[4].add_callback(partial(self.read_dm_tpdo_4))

        # 恢复之前的节点状态
        self.node.nmt.state = original_state


    def end_tpdo_readings(self):
        original_state = self.node.nmt.state
        self.node.nmt.state = "PRE-OPERATIONAL"
        time.sleep(0.1)
        self.node.tpdo.read()
        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].clear()
            self.node.tpdo[tpdo_num].enabled = False

        # Save new configuration (node must be in pre-operational)
        self.node.tpdo.save()
        self.node.nmt.state = original_state
        self.rail = None
        self.next_data = None
        self.tpdo_next_state = None
        self.data = []

    def read_dm_tpdo_1(self, message):
        """
        TPDO1 回调函数：处理状态和位置数据
        
        当收到 TPDO1 消息时调用，提取传感器状态、位置和角度信息，
        同时获取导轨的当前位置和速度。这是数据包处理的第一个阶段。
        
        参数:
            message: CANopen TPDO 消息对象，包含传感器输出数据
        """
        # 初始化新的数据包
        self.next_data = None
        self.next_data = {}
        
        # 获取导轨的当前位置、速度和时间戳
        pa = self.rail.frame_servo.get_actual_position()
        va = self.rail.frame_servo.get_actual_velocity()
        ta = self.node.tpdo[1].timestamp
        
        # 如果位置发生变化，重新读取（确保数据一致性）
        if self.rail.frame_servo.get_actual_position() != pa:
            pa = self.rail.frame_servo.get_actual_position()
            va = self.rail.frame_servo.get_actual_velocity()
            ta = self.node.tpdo[1].timestamp

        # 保存时间戳
        self.next_data["t0"] = ta
        pos = pa
        vel = va

        # 保存导轨位置和速度
        self.next_data["pos_rail"] = pos
        self.next_data["vel_rail"] = vel
        
        # 从消息中提取传感器数据（注意单位转换）
        self.next_data["x_mm"] = message["Sensor output.Posx mm x10"].raw / 10  # 从 0.1mm 转换为 mm
        self.next_data["y_mm"] = message["Sensor output.Posy mm x10"].raw / 10  # 从 0.1mm 转换为 mm

        status = message["Sensor output.Status"].raw
        angle_fine = message["Sensor output.Angle fine"].raw / 100.0  # 从 0.01 度转换为度

        self.next_data["angle"] = angle_fine
        self.next_data["status"] = status

        # 设置状态机到下一个状态，等待 TPDO2
        self.tpdo_next_state = 2

    def read_dm_tpdo_2(self, message):
        """
        TPDO2 回调函数：处理编码字符串数据（前 8 字节）
        
        当收到 TPDO2 消息时调用，提取数据矩阵的编码字符串前 8 字节。
        如果状态机不在状态 2，则重置状态机（表示数据包不完整）。
        
        参数:
            message: CANopen TPDO 消息对象，包含编码字符串数据
        """
        # 验证状态机状态：必须是状态 2（刚收到 TPDO1）
        if self.tpdo_next_state != 2:
            # 状态不匹配，重置状态机并丢弃数据
            self.tpdo_next_state = 0
            self.next_data = None
            return

        # 提取编码字符串（64 位无符号整数）
        code = message["Sensor output.Encoded string 0-7"].raw
        # 将整数转换为字节序列（小端序，8 字节）
        code_bytes = struct.pack("<Q", code)  # '<Q' 表示小端序 64 位无符号整数
        # 解码为 UTF-8 字符串，去除空字符
        code_str = code_bytes.decode("utf-8").rstrip("\x00")  # 去除末尾的空字符
        code_str = code_str.split("\x00")[0]  # 如果字符串中有空字符，只取第一部分
        self.next_data["string_0_7"] = code_str

        # 设置状态机到下一个状态，等待 TPDO3
        self.tpdo_next_state = 3

    # def read_dm_tpdo_3(self, message):
    #     if self.tpdo_next_state != 3:
    #         self.tpdo_next_state = 0
    #         self.next_data = None
    #         return

    #     code = message["Sensor output.Encoded string 8-15"].raw
    #     code_bytes = struct.pack(
    #         "<Q", code
    #     )  # '<Q' means little-endian 64-bit unsigned integer
    #     code_str = code_bytes.decode("utf-8").rstrip("\x00")  # Strip null terminators
    #     code_str = code_str.split("\x00")[0]
    #     self.next_data["string_8_15"] = code_str
    #     self.next_data["label"] = (
    #         f'{self.next_data["string_0_7"]}{self.next_data["string_8_15"]}'
    #     )

    #     self.tpdo_next_state = 4

    def read_dm_tpdo_3(self, message):
        """
        TPDO3 回调函数：处理捕获时间戳
        
        当收到 TPDO3 消息时调用，提取图像捕获的时间戳。
        如果状态机不在状态 3，则重置状态。
        
        参数:
            message: CANopen TPDO 消息对象，包含捕获时间戳
        """
        # 验证状态机状态：必须是状态 3（刚收到 TPDO2）
        if self.tpdo_next_state != 3:
            # 注意：这里调用了 _reset_state()，但该方法可能未定义
            # 应该改为重置状态机的标准操作
            self.tpdo_next_state = 0
            self.next_data = None
            return

        # 提取捕获时间戳（微秒）
        self.next_data["can_time_capture_time_us"] = message[
            "Sensor output.Capture Timestamp"
        ].raw

        # 设置状态机到下一个状态，等待 TPDO4
        self.tpdo_next_state = 4

    def read_dm_tpdo_4(self, message):
        """
        TPDO4 回调函数：处理解码时间和完成数据包
        
        当收到 TPDO4 消息时调用，这是数据包处理的最后一个阶段。
        提取解码时间、数据年龄等信息，然后将完整的数据包添加到数据列表。
        
        参数:
            message: CANopen TPDO 消息对象，包含解码时间和时间戳
        """
        # 验证状态机状态：必须是状态 4（刚收到 TPDO3）
        if self.tpdo_next_state != 4:
            # 状态不匹配，重置状态机并丢弃数据
            self.tpdo_next_state = 0
            self.next_data = None
            return
            
        # 记录数据包完成时间（Python 时间戳）
        self.next_data["tf"] = time.time()
        # 提取解码完成时间戳（CAN 时间戳，微秒）
        self.next_data["can_time_capture_time_us"] = message[
            "Sensor output.Capture Timestamp"
        ].raw
        
        # 将完整的数据包添加到数据列表
        self.data.append(self.next_data)
        
        # 重置状态机，准备接收下一个数据包
        self.tpdo_next_state = 0
        self.next_data = None

    # def read_dm_tpdo_5(self, message):
    #     if self.tpdo_next_state != 5:
    #         self.tpdo_next_state = 0
    #         self.next_data = None
    #         return
    #     self.next_data["tf"] = time.time()
    #     self.next_data["can_time_capture_time_us"] = message[
    #         "Sensor output.Capture Timestamp"
    #     ].raw
    #     self.data.append(self.next_data)
    #     self.tpdo_next_state = 0
    #     self.next_data = None


def get_labels(args):
    """
    扫描导轨并获取所有数据矩阵标签的位置信息
    
    此函数执行完整的标签扫描流程：
    1. 初始化设备和导轨
    2. 回零导轨
    3. 从 0 移动到 2000mm 再返回，收集所有检测到的标签
    4. 对每个标签计算平均位置（考虑相机旋转）
    5. 精确定位每个标签（使 x_mm 接近 0）
    
    参数:
        args: 配置参数对象，包含 interface、node_id、eds_filename 等
        
    返回:
        list: 标签信息列表，按位置排序，每个元素包含：
            - pos_rail: 导轨位置（mm）
            - label: 标签字符串
            - x_mm, y_mm: 标签在图像中的位置（mm）
            - angle: 标签角度（度）
            - theta: 使用的旋转角度（度）
    """
    interface = args.interface

    # 创建 CANopen 网络并连接
    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    
    # 初始化设备和导轨
    dm = AllcanDm(network, args)
    rail = Rail(network)

    # 启动 TPDO 读取
    dm.start_tpdo_readings(rail)
    dm.node.nmt.state = "OPERATIONAL"
    
    # 回零导轨
    logger.info("frame_reset...")
    rail.frame_reset()
    logger.info("frame_reset done.")
    
    # 移动到起始位置
    rail.frame_move(0)
    # 设置目标速度
    rail.frame_servo.save_pp_mode_target_velocity(1000)
    
    # 清空数据列表，开始扫描
    dm.data = []
    # 从 0 移动到 2000mm（扫描整个范围）
    rail.frame_move(2000)
    # 返回起始位置
    rail.frame_move(0)
    
    # 停止 TPDO 读取
    dm.node.nmt.state = "PRE-OPERATIONAL"
    time.sleep(0.1)
    data = dm.data.copy()

    # 按标签分组数据
    labels = {}
    for reading in data:
        label = reading["label"]
        if label not in labels:
            labels[label] = []
        labels[label].append(reading)

    # 相机旋转角度（度），用于校正位置计算
    theta_degrees = -4.7
    dms = {}
    
    # 对每个标签计算平均位置
    for label in labels:
        # 将角度转换为弧度
        theta_rad = math.radians(theta_degrees)

        label_positions = []
        for reading in labels[label]:
            pos_rail = reading["pos_rail"]
            x_mm = reading["x_mm"]
            y_mm = reading["y_mm"]

            # 考虑相机旋转，调整 x 坐标
            # 旋转矩阵：[cos(θ)  sin(θ)] [x]
            #          [-sin(θ) cos(θ)] [y]
            x_prime = x_mm * math.cos(theta_rad) + y_mm * math.sin(theta_rad)

            # 计算标签在导轨上的实际位置
            label_position = pos_rail - x_prime
            label_positions.append(label_position)

        # 计算平均位置
        average_label_position = sum(label_positions) / len(label_positions)

        # 计算标准差（用于评估位置精度）
        mean = average_label_position
        variance = sum((lp - mean) ** 2 for lp in label_positions) / len(
            label_positions
        )
        std_dev = math.sqrt(variance)
        
        # 保存标签信息
        dms[label] = {}
        dms[label]["pos_rail"] = mean
        dms[label]["label"] = label
        dms[label]["theta"] = theta_degrees

    # 按位置排序标签
    dms_list = list(dms.values())
    dms_list_sorted = sorted(dms_list, key=lambda x: x["pos_rail"])
    dms = dms_list_sorted

    # 精确定位每个标签（迭代调整位置，使 x_mm 接近 0）
    # 注意：假设旋转角度很小，可以使用简单的线性近似
    for d in dms:
        pos = d["pos_rail"]
        label = d["label"]
        while True:
            # 移动到计算的位置
            rail.frame_move(pos)
            pos_rail = rail.frame_servo.get_actual_position()
            # 读取当前标签位置
            reading = dm.get_dm_reading_sdo()
            x_mm = reading["x_mm"]
            y_mm = reading["y_mm"]
            angle = reading["angle"]

            # 如果 x 偏移小于 0.5mm，认为定位成功
            if abs(x_mm) <= 0.5:
                d["pos_rail"] = pos_rail
                d["x_mm"] = x_mm
                d["y_mm"] = y_mm
                d["angle"] = angle
                break
            # 根据 x 偏移调整目标位置
            pos = pos_rail - x_mm
        logger.info(f"Label {label} Position : {pos_rail:.2f} mm ")

    # 返回起始位置并断开连接
    rail.frame_move(0)
    network.disconnect()
    return dms


def add_dm_shared_arguments(parser):
    """
    为 argparse 解析器添加 ALLCAN-DM 设备的共享命令行参数
    
    此函数定义了所有与 ALLCAN-DM 设备配置相关的命令行参数。
    这些参数可以在多个测试脚本中共享使用。
    
    参数:
        parser: argparse.ArgumentParser 对象，用于添加命令行参数
    """
    # CAN 总线接口名称（如 "can0"）
    parser.add_argument(
        "--interface", type=str, required=True, default="can0", help="CANbus interface"
    )
    # CANopen 节点 ID
    parser.add_argument("--node_id", type=int, required=True, help="Node ID")
    # EDS 文件路径
    parser.add_argument("--eds-filename", type=str, required=True, help="ALLCAN-DM eds")
    parser.add_argument(
        "--threshold",
        type=int,
        default=2350,
        help="Convolution Threshold - typically 1900-2500, default:2350",
    )
    parser.add_argument(
        "--led", type=int, default=15, help="LED power - typically 20-24, default:15"
    )
    parser.add_argument("--exposure", type=int, default=300, help="Exposure time in us")
    parser.add_argument(
        "--dm-size-mm", type=int, default=23, help="Datamatrix size (edge)"
    )
    parser.add_argument(
        "--dm-size", type=int, default=16, help="Datamatrix number of cells"
    )
    parser.add_argument(
        "--nominal_distance",
        type=int,
        default=100,
        help="Nominal distance  from lens to target (mm)",
    )
    parser.add_argument(
        "--broadcast", type=int, default=0, help="Broadasts image on port 1265"
    )
    parser.add_argument(
        "--ignore-vl53",
        type=int,
        default=0,
        help="Ignores VL53 sensor - uses the nominal distance",
    )
    parser.add_argument(
        "--operation-mode",
        type=int,
        default=0,
        help="0 datamatrix Singe / 1 datamatrix Dense / 2 1D Barcode",
    )
    parser.add_argument(
        "--datamatrix-dense-offset",
        type=int,
        default=0,
        help="y-offset for datamatrix dense mode",
    )

    parser.add_argument(
        "--decode-max-time-ms",
        type=int,
        default=10,
        help="decode max time ms",
    )

    parser.add_argument(
        "--gain",
        type=int,
        default=1,
        help="Gain",
    )

    parser.add_argument(
        "--barrier",
        type=int,
        default=40,
        help="fast barrier",
    )

    parser.add_argument(
        "--step",
        type=int,
        default=1,
        help="fastStep",
    )

    parser.add_argument(
        "--epsilon",
        type=int,
        default=25,
        help="DBSCAN Epsilon",
    )

    parser.add_argument(
        "--minpoints",
        type=int,
        default=2,
        help="DBSCAN min points",
    )

    parser.add_argument(
        "--trans_type",
        type=int,
        default=1,
        help="dm result transmission type sub0 = 0 CANOPEN sub0 = 1 TCP/IP 2 tcp test 3 udp test ",
    )

    parser.add_argument(
        "--target_ip",
        type=str,
        default="",
        help="Target IP address for TCP/IP communication",
    )

    parser.add_argument(
        "--target_udp_port",
        type=int,
        default=5000,
        help="Target UDP port for UDP communication",
    )
