import socket
from loguru import logger

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", 5000))
logger.info(f"UDP data parser listening on {5000}")

while True:
    data, addr = sock.recvfrom(1024)
    logger.debug(f"Received {data}")
