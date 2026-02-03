# udp_can_compare.py
import socket
import threading
from loguru import logger

udp_timestamps = set()
can_timestamps = set()

lock = threading.Lock()


# ================= UDP 解析函数 =================

def parse_udp_payload(data: bytes):
    """
    UDP payload format:
    (x;y;angle;code;decode_time;timestamp;seq)
    """
    try:
        text = data.decode(errors="ignore").strip()
        body = text.strip("()")
        fields = body.split(";")

        if len(fields) != 7:
            raise ValueError("Invalid field count")

        return {
            "x": float(fields[0]),
            "y": float(fields[1]),
            "angle": float(fields[2]),
            "code": fields[3],
            "decode_time": int(fields[4]),
            "timestamp": int(fields[5]),   # 关键字段
            "seq": int(fields[6]),
            "raw": text,
        }

    except Exception as e:
        logger.error(f"UDP parse error: {data} | {e}")
        return None
    
# ================= UDP 接收线程 =================

def udp_receiver(port: int):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", port))
    logger.info(f"UDP listening on {port}")

    while True:
        data, _ = sock.recvfrom(1024)
        parsed = parse_udp_payload(data)
        if not parsed:
            continue

        with lock:
            udp_timestamps.add(parsed["timestamp"])


# ================= CAN 数据入口 =================

def on_can_reading(status: int, capture_timestamp: int):
    """
    CAN TPDO 数据入口
    """
    with lock:
        can_timestamps.add(capture_timestamp)

        udp_missing = can_timestamps - udp_timestamps
        can_missing = udp_timestamps - can_timestamps

    logger.info(
        f"TPDO | Status={status} | CaptureTimestamp={capture_timestamp} | "
        f"UDP缺失={len(udp_missing)} CAN缺失={len(can_missing)}"
    )
