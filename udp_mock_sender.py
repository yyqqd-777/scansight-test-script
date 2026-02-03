# udp_mock_sender.py
import socket
import time
import random

TARGET_IP = "127.0.0.1"
TARGET_PORT = 5000

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

seq = 0
base_ts = 1_000_000_000  # 模拟时间戳起点

print("UDP mock sender started")

while True:
    x = random.uniform(-10, 10)
    y = random.uniform(-10, 10)
    angle = random.uniform(-180, 180)
    code = "DM123456"
    decode_time = random.randint(5, 30)

    ts = base_ts + seq * 10   # 每帧 +10
    seq += 1

    msg = f"({x:.2f};{y:.2f};{angle:.2f};{code};{decode_time};{ts};{seq})"
    sock.sendto(msg.encode(), (TARGET_IP, TARGET_PORT))

    print("SEND:", msg)
    time.sleep(0.05)
