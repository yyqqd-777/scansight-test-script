#!/usr/bin/env python3
"""
TCP客户端脚本
连接到192.168.31.251:1000并打印接收到的数据
"""

import socket
import time
import sys
import re
from datetime import datetime
import socket
import struct
import time
import threading
import numpy as np
import cv2
import argparse
import os
import logging
from img_client import UDPImageClient

import select

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

udp_client = UDPImageClient(
    interface="en0", server_ip="192.168.31.251", server_port=1265
)


def create_tcp_client():
    """创建TCP客户端连接"""
    host = "192.168.31.251"
    port = 1000

    logging.info(f"正在连接到 {host}:{port}...")

    try:
        # 创建socket对象
        client_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

        # 设置连接超时
        client_socket.settimeout(10)

        # 连接到服务器
        client_socket.connect((host, port))
        logging.info(f"成功连接到 {host}:{port}")

        # 设置为非阻塞模式
        client_socket.setblocking(False)

        return client_socket

    except socket.timeout:
        logging.error("连接超时！")
        return None
    except ConnectionRefusedError:
        logging.error("连接被拒绝！请检查服务器是否运行。")
        return None
    except Exception as e:
        logging.error(f"连接错误: {e}")
        return None


def parse_data_message(message):
    """
    解析数据消息
    格式: (x坐标;y坐标;角度;码值;四个点坐标)
    示例: (284;-120;-730;A0000008;( 352 , 210 );( 380 , 112 );( 481 , 141 );( 450 , 241 ))

    参数含义:
    - x坐标: 单位0.1mm
    - y坐标: 单位0.1mm
    - 角度: 单位0.1度
    - 码值: 字符串
    - 四个点坐标: 单位像素
    """
    try:
        # 使用正则表达式解析数据
        pattern = r"\(([^;]+);([^;]+);([^;]+);([^;]+);(.+)\)"
        match = re.match(pattern, message.strip())

        if not match:
            return None

        x_raw, y_raw, angle_raw, code_value, points_str = match.groups()

        # 解析基本数据
        x_coord = float(x_raw) / 10.0  # 转换为mm
        y_coord = float(y_raw) / 10.0  # 转换为mm
        angle = float(angle_raw) / 10.0  # 转换为度

        # 解析四个点坐标
        points_pattern = r"\(\s*(\d+)\s*,\s*(\d+)\s*\)"
        points_matches = re.findall(points_pattern, points_str)

        if len(points_matches) != 4:
            logging.warning(f"警告: 期望4个点坐标，但找到了 {len(points_matches)} 个")

        points = [(int(x), int(y)) for x, y in points_matches]

        result = {
            "x_mm": x_coord,
            "y_mm": y_coord,
            "angle_deg": angle,
            "code": code_value,
            "points": points,
        }

        return result

    except Exception as e:
        logging.error(f"解析数据时出错: {e}")
        return None


def format_parsed_data(parsed_data):
    """格式化解析后的数据用于显示"""
    if not parsed_data:
        return "解析失败"

    output = []
    output.append(f"  位置: ({parsed_data['x_mm']:.1f}, {parsed_data['y_mm']:.1f}) mm")
    output.append(f"  角度: {parsed_data['angle_deg']:.1f}°")
    output.append(f"  码值: {parsed_data['code']}")
    output.append(f"  四个角点坐标 (像素):")

    for i, (x, y) in enumerate(parsed_data["points"], 1):
        output.append(f"    点{i}: ({x}, {y})")

    return "\n".join(output)


def handle_tcp_packet(client_socket):
    """接收并处理单个TCP数据包"""
    try:
        # 接收数据
        data = client_socket.recv(1024)

        if not data:
            logging.info("服务器关闭了连接")
            return False  # 表示连接已关闭

        # 获取当前时间戳
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

        # 尝试解码为UTF-8文本
        try:
            decoded_data = data.decode("utf-8").strip()
            logging.info(f"[{timestamp}] 接收到原始数据: {decoded_data}")

            # 尝试解析数据
            parsed_data = parse_data_message(decoded_data)
            if parsed_data:

                # set_decoder_parameters(self, result, xmm, ymm, angle_deg, code, points):
                udp_client.set_decoder_parameters(
                    result=True,  # 当数据为(0,0,0,0)时result为False
                    xmm=parsed_data["x_mm"],
                    ymm=parsed_data["y_mm"],
                    angle_deg=parsed_data["angle_deg"],
                    code=parsed_data["code"],
                    points=parsed_data["points"],
                )

            else:
                logging.warning(f"[{timestamp}] 无法解析数据格式")
                udp_client.set_decoder_parameters(
                    result=False,  # 当数据为(0,0,0,0)时result为False
                    xmm=0,
                    ymm=0,
                    angle_deg=0,
                    code=0,
                    points=None,
                )

        except UnicodeDecodeError:
            # 如果不能解码为文本，则显示十六进制
            hex_data = data.hex()
            logging.debug(
                f"[{timestamp}] 接收到二进制数据 ({len(data)} 字节): {hex_data}"
            )
            logging.debug("-" * 60)

    except BlockingIOError:
        # 在非阻塞模式下，没有数据可读
        pass
    except Exception as e:
        logging.error(f"接收TCP数据时出错: {e}")
        return False  # 表示出错

    return True  # 表示连接正常


def main():
    """主函数"""

    logging.info("客户端启动")
    logging.info("按 Ctrl+C 退出")

    logging.info("开始连接服务器...")
    logging.info("-" * 50)

    # 创建TCP连接
    client_socket = create_tcp_client()

    if client_socket is None:
        logging.error("无法建立TCP连接，退出程序")
        sys.exit(1)

    # 获取UDP套接字
    udp_socket = udp_client.sock

    # 设置要监视的套接字列表
    inputs = [client_socket, udp_socket]

    try:
        while inputs:
            # 使用select监视可读事件
            readable, _, _ = select.select(inputs, [], [], 1.0)  # 1秒超时

            for s in readable:
                if s is client_socket:
                    # 处理TCP数据
                    if not handle_tcp_packet(s):
                        # TCP连接关闭或出错
                        logging.info("TCP连接已关闭，停止接收TCP数据")
                        s.close()
                        inputs.remove(s)
                elif s is udp_socket:
                    # 处理UDP数据
                    udp_client.handle_udp_packet()

    except KeyboardInterrupt:
        logging.info("\n用户中断程序")
    finally:
        # 关闭连接
        logging.info("正在关闭所有连接...")
        if client_socket in inputs:
            client_socket.close()
        udp_client.shutdown()
        logging.info("所有连接已关闭")


if __name__ == "__main__":
    main()
