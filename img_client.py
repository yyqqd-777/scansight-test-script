import socket
import struct
import time
import threading
import numpy as np
import cv2
import argparse
# from zephyr_toolkit.ssdp.ssdp import SSDPClient


class UDPImageClient:
    def __init__(self, interface=None, server_ip=None, server_port=1265):
        self.interface = interface
        if server_ip is None:
            print("未指定服务器IP，使用SSDP自动发现设备...")
            server_ip = self._discover_device()
        else:
            print(f"使用指定的服务器IP: {server_ip}")
        
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.server_addr = (server_ip, server_port)
        print(f"连接到服务器: {self.server_addr[0]}:{self.server_addr[1]}")
        
        self.sequence = 0
        self.img_width = 0
        self.img_height = 0
        self.expected_size = 0
        self.received_data = bytearray()
        self.lock = threading.Lock()
        self.running = True

        # 启动接收心跳线程
        threading.Thread(target=self._heartbeat_thread, daemon=True).start()
    
    def _discover_device(self):
        """通过SSDP发现设备并返回IP地址"""
        client = SSDPClient(iface=self.interface)
        responses = client.m_search(st="urn:schemas-upnp-org:device:scansight:1")
        
        if not responses:
            raise Exception("未找到任何设备")
            
        if len(responses) == 1:
            location = responses[0].get('location')
            if location:
                return location.split('//')[1].split(':')[0]
            raise Exception("设备响应中未包含有效位置信息")
            
        # 多个设备时让用户选择
        print("发现多个设备，请选择：")
        for i, resp in enumerate(responses):
            print(f"{i+1}. {resp.get('location', '未知位置')}")
            
        while True:
            try:
                choice = int(input("请输入选择（1-{}）：".format(len(responses))))
                if 1 <= choice <= len(responses):
                    location = responses[choice-1].get('location')
                    if location:
                        return location.split('//')[1].split(':')[0]
                    raise Exception("设备响应中未包含有效位置信息")
                print("输入无效，请重新输入")
            except ValueError:
                print("请输入数字")

    def _heartbeat_thread(self):
        """每10秒发送心跳包[6,7](@ref)"""
        while self.running:
            self.sock.sendto(b'hello', self.server_addr)
            time.sleep(10)

    def _parse_header(self, data):
        """解析图像头部信息[1,9](@ref)"""
        # 结构：sequence(4B) + width(2B) + height(2B)
        header = struct.unpack('<IIHH', data)
        if header[0] != 0xDEADBEEF:
            print("无效的帧头")
            return
        self.sequence = header[1]
        self.img_width = header[2]
        self.img_height = header[3]
        self.expected_size = self.img_width * self.img_height

    def receiver(self):
        """数据接收主线程[3,11](@ref)"""
        while self.running:
            try:
                data, _ = self.sock.recvfrom(65535)
                
                # 处理图像头部
                if len(data) == 12:  # Header size
                    with self.lock:
                        self._parse_header(data)
                        self.received_data = bytearray()
                
                # 处理图像分片数据
                else:
                    with self.lock:
                        self.received_data.extend(data)
                        
                        # 完整图像检测
                        if len(self.received_data) >= self.expected_size:
                            print(f"Frame received: {self.img_width}x{self.img_height}")
                            self._display_image()
                            self.received_data.clear()

            except BlockingIOError:
                time.sleep(0.01)
            except Exception as e:
                print(f"接收错误: {str(e)}")

    def _display_image(self):
        """显示灰度图像[2,10](@ref)"""
        if len(self.received_data) != self.expected_size:
            print("数据不完整，丢弃帧")
            return

        try:
            # 转换为numpy数组并重塑维度
            img_array = np.frombuffer(self.received_data, dtype=np.uint8)
            img_array = img_array.reshape((self.img_height, self.img_width))
            
            # 使用OpenCV显示
            cv2.imshow('Gray Image', img_array)
            if cv2.waitKey(1) == 27:  # ESC退出
                self.shutdown()
                
        except Exception as e:
            print(f"图像显示错误: {str(e)}")

    def shutdown(self):
        """清理资源"""
        self.running = False
        cv2.destroyAllWindows()
        self.sock.close()
        print("客户端已关闭")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="UDP图像客户端")
    parser.add_argument("-i", "--interface", help="指定网络接口")
    parser.add_argument("--ip", "--server-ip", dest="server_ip", help="指定服务器IP地址（如不指定则使用SSDP自动发现）")
    parser.add_argument("-p", "--port", dest="server_port", type=int, default=1265, help="指定服务器端口（默认1265）")
    args = parser.parse_args()
    
    client = UDPImageClient(interface=args.interface, server_ip=args.server_ip, server_port=args.server_port)
    try:
        while True:
            client.receiver()
    except KeyboardInterrupt:
        client.shutdown()