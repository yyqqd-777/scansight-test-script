import os
import sys
import time
from threading import Thread
import threading
import time
import threading
import socket
import struct
import json


from loguru import logger
import canopen

sys.path.append("..")
from cia402 import FlowServo

""" 电机细分 10000; 减速比 1; 齿轮 25; 齿距 3mm """
""" 133.3333 = 1 / (25 * 3) * 1 * 10000 """
servo_config = {
    "nodeid": 0x7E,
    "control mode": "PROFILED POSITION",
    "acceleration": 11000,
    "deceleration": 11000,
    "max velocity": 3500,
    "coefficient": 133.3333,
    "direction": 1,
    "home speed": 300,
    "home offset": 0,
    "home torque": 1000,
}

""" 同步时间 """
SYNC_TIME = 0.01


def is_fault(frame_servo) -> bool:
    return frame_servo.is_fault()


def frame_reset(frame_servo) -> bool:
    logger.info("frame reset thread start.")
    frame_servo.home_reset_of_negative_sensor_limit()
    logger.info("frame reset thread finish.")
    frame_servo.enable()
    return not is_fault(frame_servo)


def frame_move(frame_servo, position_mm) -> bool:
    logger.info("frame move thread start.")
    if position_mm < 0:
        position_mm = 0
    if position_mm > 2000:
        position_mm = 2000
    frame_servo.save_pp_mode_target_position(position_mm)
    frame_servo.pp_mode_move()
    logger.info("frame move thread finish.")
    return True  # not is_fault(frame_servo)


class Point:
    def __init__(self, x=0, y=0):
        self.x = x
        self.y = y

    def __eq__(self, other):
        return self.x == other.x and self.y == other.y

    def distance_to(self, b):
        return (self.x - b.x) ** 2 + (self.y - b.y) ** 0.5

    def __str__(self):
        return f"Point(x={self.x}, y={self.y})"

    def to_json(self):
        return {"x": self.x, "y": self.y}


class TimesUs:
    def __init__(self):
        self.total = 0
        self.resize = 0
        self.convolve = 0
        self.find_coords = 0
        self.find_clusters = 0
        self.find_center = 0
        self.crop_and_blur = 0
        self.zxing = 0
        self.fill_result = 0

    def to_json(self):
        return {
            "total": self.total,
            "resize": self.resize,
            "convolve": self.convolve,
            "find_coords": self.find_coords,
            "find_clusters": self.find_clusters,
            "find_center": self.find_center,
            "crop_and_blur": self.crop_and_blur,
            "zxing": self.zxing,
            "fill_result": self.fill_result,
        }


class CodeReading:
    def __init__(self):
        self.frame_count = 0
        self.frame_aq_time_ms = 0
        self.datamatrix_pos = Point()
        self.datamatrix_pos_mm10 = Point()
        self.d_mm = 0
        self.center = Point()
        self.size = Point()
        self.crop_corner = Point()
        self.crop_size = Point()
        self.dm_corners = [Point() for _ in range(4)]
        self.angle = 0
        self.angle_fine = 0
        self.data = ""
        self.valid = False
        self.coords_found = 0
        self.convolution_max = 0
        self.convolution_min = 0
        self.clusters = []
        self.datamatrix_cluster = []
        self.coords = []
        self.times = TimesUs()

    def deserialize(self, buffer):
        offset = 0

        # Read valid (uint8_t)
        self.valid = struct.unpack_from("!B", buffer, offset)[0]
        offset += 1

        # Read angle (int32_t)
        self.angle = struct.unpack_from("!i", buffer, offset)[0]
        offset += 4

        # Read angle_fine (int32_t)
        self.angle_fine = struct.unpack_from("!i", buffer, offset)[0]
        offset += 4

        # Read Points: datamatrix_pos, datamatrix_pos_mm10, center, size, crop_corner, crop_size
        points = [
            self.datamatrix_pos,
            self.datamatrix_pos_mm10,
            self.center,
            self.size,
            self.crop_corner,
            self.crop_size,
        ]
        for pt in points:
            pt.x = struct.unpack_from("!i", buffer, offset)[0]
            offset += 4
            pt.y = struct.unpack_from("!i", buffer, offset)[0]
            offset += 4

        # Read dm_corners[4]
        for i in range(4):
            pt = self.dm_corners[i]
            pt.x = struct.unpack_from("!i", buffer, offset)[0]
            offset += 4
            pt.y = struct.unpack_from("!i", buffer, offset)[0]
            offset += 4

        # Read data[51]
        self.data = (
            struct.unpack_from("!51s", buffer, offset)[0].decode("utf-8").rstrip("\x00")
        )
        offset += 51

        # Read TimesUs fields (uint32_t each)
        times_fields = [
            "total",
            "resize",
            "convolve",
            "find_coords",
            "find_clusters",
            "find_center",
            "crop_and_blur",
            "zxing",
            "fill_result",
        ]
        for field in times_fields:
            value = struct.unpack_from("!I", buffer, offset)[0]
            setattr(self.times, field, value)
            offset += 4

        # Read frame_aq_time_ms (uint64_t)
        self.frame_aq_time_ms = struct.unpack_from("!Q", buffer, offset)[0]
        offset += 8

    def to_json(self):
        return json.dumps(
            {
                "frame_count": self.frame_count,
                "frame_aq_time_ms": self.frame_aq_time_ms,
                "datamatrix_pos": self.datamatrix_pos.to_json(),
                "datamatrix_pos_mm10": self.datamatrix_pos_mm10.to_json(),
                "d_mm": self.d_mm,
                "center": self.center.to_json(),
                "size": self.size.to_json(),
                "crop_corner": self.crop_corner.to_json(),
                "crop_size": self.crop_size.to_json(),
                "dm_corners": [pt.to_json() for pt in self.dm_corners],
                "angle": self.angle,
                "angle_fine": self.angle_fine,
                "data": self.data,
                "valid": bool(self.valid),
                "coords_found": self.coords_found,
                "convolution_max": self.convolution_max,
                "convolution_min": self.convolution_min,
                "clusters": [
                    [pt.to_json() for pt in cluster] for cluster in self.clusters
                ],
                "datamatrix_cluster": [pt.to_json() for pt in self.datamatrix_cluster],
                "coords": [pt.to_json() for pt in self.coords],
                "times": self.times.to_json(),
            },
            indent=4,
        )


def move_and_read(frame_servo, target_pos):
    port = 2345
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("", port))
    movement_data = []
    cnt = 0
    last_received_time_us = 0

    def move_servo():
        frame_move(frame_servo, target_pos)

    # Create and start a new thread to move the servo
    move_thread = threading.Thread(target=move_servo)
    move_thread.start()

    while move_thread.is_alive():
        data, addr = sock.recvfrom(1024)
        current_time = time.time()
        current_pos = frame_servo.get_actual_position()
        current_vel = frame_servo.get_actual_velocity()

        reading = CodeReading()
        reading.deserialize(data)
        movement_data.append(
            {
                "time": current_time,
                "pos_mm": current_pos,
                "vel_mm_s": current_vel,
                "reading": reading,
            }
        )
    sock.close()
    return movement_data


def move_to(frame_servo, target_pos):
    """
    Moves the servo to the target position and records time and position during the movement.

    :param frame_servo: The servo object.
    :param target_pos: The target position to move the servo to.
    :return: A list of tuples containing time and position during the movement.
    """
    logger.info(f"going to {target_pos}")
    # List to store {time, position}
    movement_data = []

    # Function to perform the blocking frame_move in a separate thread
    def move_servo():
        frame_move(frame_servo, target_pos)

    initial_pos = frame_servo.get_actual_position()
    initial_vel = frame_servo.get_actual_velocity()
    start_time = time.time()

    movement_data.append((start_time - start_time, initial_pos, initial_vel))

    # Create and start a new thread to move the servo
    move_thread = threading.Thread(target=move_servo)
    move_thread.start()

    while move_thread.is_alive():
        current_pos = frame_servo.get_actual_position()
        initial_vel = frame_servo.get_actual_velocity()
        current_time = time.time()
        movement_data.append((current_time - start_time, current_pos, initial_vel))
        time.sleep(0.01)

    end_time = time.time()
    final_pos = frame_servo.get_actual_position()
    initial_vel = frame_servo.get_actual_velocity()
    movement_data.append((end_time - start_time, final_pos, initial_vel))

    return movement_data


def main():
    logger.info("start")
    network = canopen.Network()
    network.connect(channel="can0", bustype="socketcan")
    frame_servo = FlowServo(
        network, SYNC_TIME, servo_config, eds="./cia402/flowservo.eds"
    )

    frame_servo.canopen_init()
    frame_servo.canopen_node.sdo["digital input control"][
        "special function enable"
    ].raw = 0x07
    network.sync.start(SYNC_TIME)
    frame_servo.init_402()
    frame_reset(frame_servo)
    frame_move(frame_servo, 0)

    min = 1000
    c1 = 0
    c2 = 0
    c3 = 0
    c4 = 0
    npasses = 50

    for n in range(npasses):
        target_position = 1900
        frame_move(frame_servo, 100)
        ret = move_and_read(frame_servo, target_position)
        print(f"total of readings: {len(ret)}")
        c = 0
        for entry in ret:
            if entry["reading"].valid:
                pos_mm = entry["pos_mm"]
                vel_mm_s = entry["vel_mm_s"]
                print(f"position: {pos_mm} mm velocity: {vel_mm_s} mm/s")
                c += 1
        if c < min:
            min = c
            print(f"min={min}")
        if c == 1:
            c1 += 1
        if c == 2:
            c2 += 1
        if c == 3:
            c3 += 1
        if c == 4:
            c4 += 1

    frame_move(frame_servo, 0)
    print(f"minimum readings per pass: {min}")
    print(f"total passes: {npasses}")
    print(
        f"1 reading: {c1} passes, 2 readings: {c2} passes, 3 readings: {c3} passes, 4 readings: {c4} passes"
    )

    network.disconnect()
    logger.info("end")


if __name__ == "__main__":

    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
