import socket
import threading
import time
from loguru import logger

# =========================
# 全局状态
# =========================
udp_timestamps = set()
can_timestamps = set()

lock = threading.Lock()

UDP_PORT = 5000


# =========================
# UDP 接收线程
# =========================
def udp_receiver():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", UDP_PORT))
    logger.info(f"UDP listening on {UDP_PORT}")

    while True:
        data, _ = sock.recvfrom(1024)
        text = data.decode().strip()

        try:
            # (x;y;angle;code;decode_time;timestamp;seq)
            body = text.strip("()")
            fields = body.split(";")
            ts = int(fields[5])

            with lock:
                udp_timestamps.add(ts)

        except Exception as e:
            logger.error(f"UDP parse error: {text} {e}")


# =========================
# CAN 数据入口（真实 / 模拟）
# =========================
def on_can_reading(status, capture_timestamp):
    """
    每次收到 TPDO 就调用一次
    """
    with lock:
        can_timestamps.add(capture_timestamp)

        udp_missing = can_timestamps - udp_timestamps
        can_missing = udp_timestamps - can_timestamps

    logger.info(
        f"CAN status={status} ts={capture_timestamp} | "
        f"UDP缺失={len(udp_missing)} CAN缺失={len(can_missing)}"
    )


# =========================
# CAN 模拟线程（验证用）
# =========================
def mock_can_generator():
    ts = 1_000_000_000
    while True:
        status = 0
        ts += 10
        on_can_reading(status, ts)
        time.sleep(0.06)


# =========================
# 主程序
# =========================
if __name__ == "__main__":
    logger.add(
        sink=lambda msg: print(msg, end=""),
        level="INFO"
    )

    # UDP 接收线程
    threading.Thread(target=udp_receiver, daemon=True).start()

    # ====== 方式一：先用模拟 CAN 验证 ======
    threading.Thread(target=mock_can_generator, daemon=True).start()

    # ====== 方式二：真实 CAN 时 ======
    # 在你的 continuous_reading.py 里
    # 每次 TPDO 收到后调用：
    #
    # on_can_reading(
    #     reading["status"],
    #     reading["Capture Timestamp"]
    # )

    while True:
        time.sleep(1)



# 在现在的 continuous_reading.py 里，加一行：

# on_can_reading(
#     reading["status"],
#     reading["Capture Timestamp"]
# )

# 注意：

# 不判断 status
# 只要 TPDO 来一次就对比一次
