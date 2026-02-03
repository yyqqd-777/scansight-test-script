import canopen
import time
import argparse
import os
import sys
import threading
import logging
from loguru import logger

from shared import AllcanDm,Rail,add_dm_shared_arguments, get_labels





def main():
    logging.getLogger('canopen').setLevel(logging.WARNING)
    logger.remove()
    logger.add(sys.stderr, level="INFO", filter=lambda record: not record["name"].startswith(("canopen.lss", "cia402")))
    logger.add(sys.stderr, level="WARNING", filter=lambda record: record["name"].startswith(("canopen.lss", "cia402")))

    
    parser = argparse.ArgumentParser(description="LED testing script.")
    add_dm_shared_arguments(parser)
                        
    args = parser.parse_args()


    logger.info("Start")
    
    labels=get_labels(args)
    for label in labels:
        pos=label['pos_rail']
        str=label['label']
        x_mm=label["x_mm"]
        y_mm=label["y_mm"]
        angle=label["angle"]
        logger.info(f"{pos} mm : {str}   x_mm={x_mm}  y_mm={y_mm} angle={angle:.1f}")
    
    
    time.sleep(1)

    return



if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
