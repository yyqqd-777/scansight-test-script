import canopen
import time
import argparse
import os
import sys
import threading
from loguru import logger
import logging
import threading
from  shared import AllcanDm,add_dm_shared_arguments ,Rail, read_pgm_file, calculate_brightness, linear_regression




def main():
    logging.getLogger('canopen').setLevel(logging.WARNING)
    logger.remove()
    logger.add(sys.stderr, level="INFO", filter=lambda record: not record["name"].startswith(("canopen.lss", "cia402")))
    logger.add(sys.stderr, level="WARNING", filter=lambda record: record["name"].startswith(("canopen.lss", "cia402")))

    
    parser = argparse.ArgumentParser(description="LED testing script.")
    add_dm_shared_arguments(parser)
    parser.add_argument("--has-rail",type=int,default=0,help="0 - has no rail, 1 has rail and will move it")
    parser.add_argument("--rail-position",type=int,default=1050,help="Rail position in mm (0-2000, default: 1050)")
    parser.add_argument("--image-folder",type=str,default="./tmp",help="Folder to save the LED images")
                        
    args = parser.parse_args()

    
    image_folder = args.image_folder
    rail_position = args.rail_position
    has_rail=args.has_rail
    interface=args.interface
    

    logger.info("Start")
    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    dm=AllcanDm(network,args)
    
    LED_min=dm.node.sdo["Sensor configuration"]["LED power control"].od.min
    LED_max=dm.node.sdo["Sensor configuration"]["LED power control"].od.max
    
    dm.node.sdo["Sensor configuration"]["LED power control"].raw = LED_min

    start_value = ((LED_min + 4) // 5) * 5
    led_values = list(range(start_value, LED_max, 5))
    led_values = [LED_min] + led_values + [LED_max]
    led_values = list(dict.fromkeys(led_values))  # This preserves the order and removes duplicates

    logger.info(f"LED values={led_values}")

    if has_rail:
        rail=Rail(network)
        rail.frame_move(rail_position)
        time.sleep(0.5)        

    
    
    for led_pwm in led_values:
        logger.info(f"reading image for led pwm = {led_pwm}")
        dm.node.sdo["Sensor configuration"]["LED power control"].raw = led_pwm
        time.sleep(5)            
        img_filename= f"{image_folder}/led_{led_pwm:02}.pgm"      
        dm.read_pgm_image(img_filename,use_block_transfer=True,already_requested=False)                
                        
    network.disconnect()

    brightness = []
    for led_pwm in led_values:
        filename = f"{image_folder}/led_{led_pwm:02}.pgm"
        pixels = read_pgm_file(filename)
        brightness_image = calculate_brightness(pixels)
        logger.info(f"PWM: {led_pwm}, Brightness: {brightness_image:.2f}")
        brightness.append(brightness_image)

    a, b, R_squared = linear_regression(led_values, brightness)

    # Print the results
    logger.info(f"The fitted line is: brightness = {a:.4f} * PWM + {b:.4f}")
    logger.info(f"R-squared: {R_squared:.4f}")

    if R_squared > 0.9:
        logger.info(f"GOOD: PWM can control brightness linearly.")
    else:
        logger.info(f"BAD: PWM cannot control brightness linearly.")

    if a < 0:
        logger.info(f"BAD: PWM increases and brightness does not increase!")
    if a >= 0 and a < 1.5:
        logger.info(f"BAD: PWM has little impact on brightness!")

    logger.info("End")


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)

