#!/usr/bin/env python3

import sys
# import time
import requests
# from threading import Thread
from loguru import logger

CAMERA_URL = "http://10.0.5.217:8088/"


def move(position_mm):
    """ 移动到目标 """
    r = requests.get(CAMERA_URL + "frame_move?position=" + str(position_mm))
    success = r.json()['success']
    if success != True:
        logger.error(f"move error: {position_mm}mm")
        sys.exit()

def main():
    logger.info("start...")
    # hbot_control = HbotControl(WIPER_LEFT_URL, WIPER_RIGHT_URL, PORTER_URL, SASH_URL, 0.1)

    """ 确认控制指令 """
    if sys.argv[1] == "move":
        position_mm = int(sys.argv[2])
        if (position_mm < 0) and (position_mm > 2000):
            logger.info("Distance error, please enter absolute distance, unit mm.")
        else :
            logger.info(f"Move to the absolute target {position_mm}mm.")
            move(position_mm)

        logger.info("move complete.")
        sys.exit()
    else :
        logger.info("Instruction error.")

    logger.info("end")

if __name__ == '__main__':
    main()
