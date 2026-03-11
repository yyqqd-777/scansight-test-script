import socket
import struct
import time
import threading
import numpy as np
import cv2
import argparse
import os
import logging
import re
from typing import List, Tuple, Optional, Dict
from dataclasses import dataclass
from PIL import Image
from decode_result_parser import DecodeResultParser
from decode_result_parser import IMG_TYPE_NONE
from decode_result_parser import IMG_TYPE_ORI
from decode_result_parser import IMG_TYPE_CROP
from decode_result_parser import DATA_TYPE_NONE
from decode_result_parser import DATA_TYPE_IMAGE_DATA
from decode_result_parser import DATA_TYPE_RESULT_DATA


# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


class UDPImageClient:
    def __init__(
        self,
        interface=None,
        server_ip=None,
        server_port=1265,
        receive_count=5,
        images_dir="images/",
        save_images=False,
    ):
        self.interface = interface
        if server_ip is None:
            logging.warning("请指定服务器IP或使用SSDP发现设备功能")
        else:
            logging.info(f"使用指定的服务器IP: {server_ip}")

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.server_addr = (server_ip, server_port)
        logging.info(f"连接到服务器: {self.server_addr[0]}:{self.server_addr[1]}")

        self.sequence = 0
        self.img_width = 0
        self.img_height = 0
        self.expected_size = 0
        self.received_data = bytearray()
        self.lock = threading.Lock()
        self.running = True

        self.xmm = 0
        self.ymm = 0
        self.angle_deg = 0
        self.code = 0
        self.points = {}
        self.result = False
        self.has_new_parameters = False
        self.receive_count = receive_count
        self.last_image = None
        self.images_dir = images_dir
        self.data_type = DATA_TYPE_NONE
        self.save_images = save_images

        # 启动接收心跳线程
        threading.Thread(target=self._heartbeat_thread, daemon=True).start()

    def save_image(self):
        if len(self.received_data) != self.expected_size:
            logging.warning("保存图片 数据不完整，丢弃帧")
            return

        try:
            # 转换为numpy数组并重塑维度
            img_array = np.frombuffer(self.received_data, dtype=np.uint8)
            img_array = img_array.reshape((self.img_height, self.img_width))
            # 保存最后一张图像用于保存时使用
            # 使用OpenCV显示
            saved_image = img_array

            image_info = ""
            if self.image_type == IMG_TYPE_CROP:
                image_info = "_crop"

            # 3. 使用 Pillow 保存为 8-bit BMP
            im = Image.fromarray(saved_image)
            im = im.convert("L")  # 确保是 8 位灰度
            im.save(
                f"{self.images_dir}/{self.sequence}{image_info}.bmp",
                format="BMP",
            )

        except Exception as e:
            logging.error(f"图像显示错误: {str(e)}")

    def set_decoder_parameters(self, result, xmm, ymm, angle_deg, code, points):
        """设置解码参数"""
        with self.lock:
            self.result = result
            if result:
                self.xmm = xmm
                self.ymm = ymm
                self.angle_deg = angle_deg
                self.code = code
                self.points = points

            self.has_new_parameters = True

    def _heartbeat_thread(self):
        """每10秒发送心跳包[6,7](@ref)"""
        while self.running:
            self.sock.sendto(b"hello", self.server_addr)
            time.sleep(3)

    def _parse_header(self, data):
        """解析图像头部信息[1,9](@ref)"""
        # 结构：sequence(4B) + width(2B) + height(2B)
        header = struct.unpack("<IIHHI", data)
        if header[0] != 0xDEADBEEF:
            logging.error("无效的帧头")
            return False
        self.sequence = header[1]
        self.img_width = header[2]
        self.img_height = header[3]
        self.expected_size = self.img_width * self.img_height
        self.image_type = header[4]
        print(f"image_type = {self.image_type} width = {self.img_width} height = {self.img_height}")
        self.data_type = DATA_TYPE_IMAGE_DATA
        return True

    def _parser_result_header(self, data):
        """解析结果头部信息"""
        header = struct.unpack("<II", data)
        if header[0] != 0xBEEFDEAD:
            logging.error("无效的结果帧头")
            return False
        self.data_type = DATA_TYPE_RESULT_DATA
        self.expected_size = header[1]
        return True

    def handle_udp_packet(self):
        """处理单个UDP数据包"""
        try:
            data, _ = self.sock.recvfrom(65535)
            # 处理图像头部
            if len(data) == 16 and self._parse_header(data):  # Header size
                self.received_data = bytearray()
            elif len(data) == 8 and self._parser_result_header(data):
                self.received_data = bytearray()

            # 处理图像分片数据
            else:
                self.received_data.extend(data)
                # fmt: off
                if ( self.expected_size > 0 and len(self.received_data) >= self.expected_size ):
                # fmt: on
                    if self.data_type == DATA_TYPE_RESULT_DATA:
                        # 处理解码结果数据包
                        # parser = DecodeResultParser()
                        print("收到解码结果数据包 = ", self.received_data)
                            # summary = parser.get_summary()
                            # if summary["time_info"]:
                            #     result = "成功" if summary["time_info"].decode_success else "失败"
                            #     logging.info(f"解码结果: {result}")
                        if self.save_images:
                            # fmt: off
                            with open(f"{self.images_dir}/{self.sequence}.txt", "w") as f:
                                f.write(self.received_data.decode("utf-8", errors="ignore"))
                            # fmt: on

                        self.received_data.clear()

                    if self.data_type == DATA_TYPE_IMAGE_DATA:
                        if self.image_type == IMG_TYPE_ORI:
                            self._display_image()
                        if self.save_images:
                            self.save_image()
                        self.received_data.clear()

        except BlockingIOError:
            # 在非阻塞模式下，没有数据时会引发此异常，可以忽略
            pass
        except Exception as e:
            logging.error(f"处理UDP数据包时出错: {str(e)}")

    def receiver(self):
        """数据接收主线程[3,11](@ref)"""
        logging.info("----------------- 开始接收图像数据...")
        while self.running:
            self.handle_udp_packet()

    def _display_image(self):
        """显示灰度图像[2,10](@ref)"""
        if len(self.received_data) != self.expected_size:
            logging.warning("数据不完整，丢弃帧")
            return

        try:
            # 转换为numpy数组并重塑维度
            img_array = np.frombuffer(self.received_data, dtype=np.uint8)
            img_array = img_array.reshape((self.img_height, self.img_width))

            # 保存最后一张图像用于保存时使用
            self.last_image = img_array.copy()

            cv2.imshow("Gray Imagee", img_array)
            saved_image = img_array

            from PIL import Image

            # 3. 使用 Pillow 保存为 8-bit BMP
            im = Image.fromarray(saved_image)
            im = im.convert("L")  # 确保是 8 位灰度

            if cv2.waitKey(1) == 27:  # ESC退出
                self.shutdown()

        except Exception as e:
            logging.error(f"图像显示错误: {str(e)}")

    def shutdown(self):
        """清理资源"""
        self.running = False
        cv2.destroyAllWindows()
        self.sock.close()
        logging.info("客户端已关闭")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="UDP图像客户端")
    parser.add_argument("-i", "--interface", help="指定网络接口")
    parser.add_argument(
        "--ip",
        "--server-ip",
        dest="server_ip",
        help="指定服务器IP地址（如不指定则使用SSDP自动发现）",
    )
    parser.add_argument(
        "-p",
        "--port",
        dest="server_port",
        type=int,
        default=1265,
        help="指定服务器端口（默认1265）",
    )
    parser.add_argument(
        "-s",
        "--save",
        dest="save",
        type=bool,
        default=False,
        help="是否保存接收到的图像（默认False）",
    )
    parser.add_argument(
        "--dir",
        dest="images_dir",
        type=str,
        default="images/",
        help="保存图像的目录（默认images/）",
    )
    args = parser.parse_args()

    client = UDPImageClient(
        interface=args.interface,
        server_ip=args.server_ip,
        server_port=args.server_port,
        images_dir=args.images_dir,
        save_images=args.save,
    )
    # client = UDPImageClient(
    #     interface="en0", server_ip="192.168.31.210", server_port=1265
    # )
    client.set_decoder_parameters(False, 0, 0, 0, 0, {})
    try:
        while True:
            client.receiver()
    except KeyboardInterrupt:
        client.shutdown()
