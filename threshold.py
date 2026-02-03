import canopen
import time
import argparse
import sys
import logging
from loguru import logger
import threading
import os
from shared import AllcanDm, add_dm_shared_arguments,Rail



def main():
    logging.getLogger('canopen').setLevel(logging.WARNING)
    logger.remove()
    logger.add(sys.stderr, level="INFO", filter=lambda record: not record["name"].startswith(("canopen.lss", "cia402")))
    logger.add(sys.stderr, level="WARNING", filter=lambda record: record["name"].startswith(("canopen.lss", "cia402")))

    
    parser = argparse.ArgumentParser(description="LED testing script.")
    add_dm_shared_arguments(parser)
    parser.add_argument("--has-rail",type=int,default=0,help="0 - has no rail, 1 has rail and will move it")
    parser.add_argument("--rail-position",type=int,default=1050,help="Rail position in mm (0-2000, default: 1050)")

    
    args = parser.parse_args()
    rail_position = args.rail_position
    has_rail=args.has_rail
    interface=args.interface

    logger.info("Start")
    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    dm=AllcanDm(network,args)
    
    time.sleep(5)
        
    dm.node.nmt.state = "OPERATIONAL"

    rail=None
    if has_rail:
        rail=Rail(network)
        rail.frame_move( rail_position)
        time.sleep(0.5)
        
   
    start_value = 1500
    end_value = 3500

    conv_threshold_values = list(range(start_value, end_value + 1, 100))
    first=None
    last=None

    for threshold in conv_threshold_values:
        dm.node.sdo["Sensor configuration"]["Convolution threshold"].raw = threshold
        logger.info(f"Set threshold to {threshold} and restarting the DM Engine")
        time.sleep(5)

        
        status=dm.node.sdo["Sensor output"]["Status"].raw #status
        x_px=dm.node.sdo["Sensor output"]["Posx px"].raw 
        y_px=dm.node.sdo["Sensor output"]["Posy px"].raw 
        angle_fine=dm.node.sdo[0x2110][7].raw /100.0
        logger.info(f"threshold = {threshold}  status= {status:1} - ({x_px:3} , {y_px:3})  {angle_fine} degrees")            
        if first==None and status==0:
            first=threshold
        if status==0:
            last=threshold

    logger.info(f"threshold  range for LED={args.led} and exposure={args.exposure} = {first}-{last}")            


    network.disconnect()
    
    logger.info("End")


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
