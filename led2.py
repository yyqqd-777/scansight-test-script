import canopen
import time
import argparse
import os
import sys
import threading
from loguru import logger
import threading
from  shared import AllcanDm,add_dm_shared_arguments 




def main():
    
    
    parser = argparse.ArgumentParser(description="LED testing script.")
    add_dm_shared_arguments(parser)
    parser.add_argument("--image-folder",type=str,default="./tmp",help="Folder to save the LED images")
                        
    args = parser.parse_args()

    
    image_folder = args.image_folder
    interface=args.interface
    

    logger.info("Start")
    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    dm=AllcanDm(network,args)
    
    label=dm.node.sdo["Sensor output"]["Encoded string"].raw
    logger.info(f"Label: {label}")

    
    LED_min=dm.node.sdo["Sensor configuration"]["LED power control"].od.min
    LED_max=dm.node.sdo["Sensor configuration"]["LED power control"].od.max
    
    dm.node.sdo["Sensor configuration"]["LED power control"].raw = LED_min

    try:
        while True:        
            for led in range(LED_min,LED_max+1):
                logger.info(f"reading image for led pwm = {led}")
                dm.node.sdo["Sensor configuration"]["LED power control"].raw = led
                time.sleep(1)                
    except KeyboardInterrupt:
        pass
                        
    network.disconnect()


    logger.info("End")


if __name__ == "__main__":
    main()


