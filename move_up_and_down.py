import os
import sys
import time
from threading import Thread
import threading
import time
import threading
import traceback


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
    "max velocity": 300,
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
    frame_servo.canopen_node.nmt.state = "RESET"
    time.sleep(1)

    try:
        if True:
            print("frame_servo.canopen_init()")
            frame_servo.canopen_init()
            time.sleep(0.1)
            print(f"Current NMT state: {frame_servo.canopen_node.nmt.state}")
            print(
                "frame_servo.canopen_node.sdo['digital input control']['special function enable'].raw = 0x07"
            )
            frame_servo.canopen_node.sdo["digital input control"][
                "special function enable"
            ].raw = 0x07
            print("network.sync.start(SYNC_TIME)")
            network.sync.start(SYNC_TIME)
            time.sleep(0.1)
            print("frame_servo.init_402()")
            frame_servo.init_402()
            time.sleep(0.1)
            print("frame_reset(frame_servo)")
            frame_reset(frame_servo)
            print("frame_move(frame_servo,0)")
            frame_move(frame_servo, 0)
            print("frame_move(frame_servo,2000)")
            frame_move(frame_servo, 2000)
        else:
            pass

    except Exception as e:
        print("Servo did not respond.")
        print(f"Error: {e}")
        traceback.print_exc()

    network.disconnect()
    logger.info("end")


if __name__ == "__main__":

    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
