import canopen
import time
import argparse
import sys
import logging
from loguru import logger
import threading
import os
from shared import AllcanDm, add_dm_shared_arguments,Rail,read_pgm_file,calculate_brightness,linear_regression




def create_exp_list(exp_min, exp_max,factor=2):
    # Initialize the list with the minimum value
    exposure_values = [exp_min]

    # Generate exposure values by doubling the previous value (100% increment)
    while int(exposure_values[-1] * factor) <= exp_max:
        exposure_values.append(int(exposure_values[-1] * factor))

    # Ensure that exposure_max is added at the end even if not in range
    if exposure_values[-1] < exp_max:
        exposure_values.append(exp_max)

    return exposure_values





def main():
    logging.getLogger('canopen').setLevel(logging.WARNING)
    logger.remove()
    logger.add(sys.stderr, level="INFO", filter=lambda record: not record["name"].startswith(("canopen.lss", "cia402")))
    logger.add(sys.stderr, level="WARNING", filter=lambda record: record["name"].startswith(("canopen.lss", "cia402")))

    
    parser = argparse.ArgumentParser(description="LED testing script.")
    add_dm_shared_arguments(parser)
    parser.add_argument("--has-rail",type=int,default=0,help="0 - has no rail, 1 has rail and will move it")
    parser.add_argument("--rail-position",type=int,default=1050,help="Rail position in mm (0-2000, default: 1050)")
    parser.add_argument("--image-folder",type=str,default="./tmp",help="folder to save the images - default: ./tmp")
    

    
    args = parser.parse_args()
    rail_position = args.rail_position
    has_rail=args.has_rail
    interface=args.interface
    image_folder=args.image_folder

    logger.info("Start")
    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    dm=AllcanDm(network,args)
    
    time.sleep(5)
        
    dm.node.nmt.state = "OPERATIONAL"

    if has_rail:
        rail=Rail(network)
        rail.frame_move( rail_position)
        time.sleep(0.5)
        

    exposure_min=dm.node.sdo["Sensor configuration"]["Exposure"].od.min
    exposure_max=dm.node.sdo["Sensor configuration"]["Exposure"].od.max
    
    dm.node.sdo["Sensor configuration"]["Exposure"].raw = exposure_min


    exposures = create_exp_list(exposure_min, exposure_max,factor=1.5)
    logger.info(f"Exposure values [us]={exposures}")

    


    
    for exposure_us in exposures:
        logger.info(f"reading image for exposure = {exposure_us} us")
        dm.node.sdo["Sensor configuration"]["Exposure"].raw = exposure_us
        time.sleep(2)            
        img_filename= f"{image_folder}/exposure_{exposure_us:02}_us.pgm"
        dm.read_pgm_image(img_filename,use_block_transfer=True)                
                        
    network.disconnect()

    brightness = []
    for exposure_us in exposures:
        filename = f"{image_folder}/exposure_{exposure_us:02}_us.pgm"
        pixels = read_pgm_file(filename)
        brightness_image = calculate_brightness(pixels)
        logger.info(f"Exposure : {exposure_us} us, Brightness: {brightness_image:.2f}")
        brightness.append(brightness_image)

    a, b, R_squared = linear_regression(exposures, brightness)

    # Print the results
    logger.info(f"The fitted line is: brightness = {a:.4f} * PWM + {b:.4f}")
    logger.info(f"R-squared: {R_squared:.4f}")

    if R_squared > 0.9:
        logger.info(f"GOOD: Exposure can control brightness linearly.")
    else:
        logger.info(f"BAD: Exposure cannot control brightness linearly.")

    if a < 0:
        logger.info(f"BAD: Exposure increases and brightness does not increase!")
    if a >= 0 and a < 1.5:
        logger.info(f"BAD: Exposure has little impact on brightness!")

    logger.info("End")


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
