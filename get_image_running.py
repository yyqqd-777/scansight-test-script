import canopen
import time
import argparse
import os
import sys
import threading
import logging
from loguru import logger
from shared import AllcanDm,Rail,add_dm_shared_arguments, get_labels, SYNC_TIME





def main():
    logging.getLogger('canopen').setLevel(logging.WARNING)
    logger.remove()
    logger.add(sys.stderr, level="INFO", filter=lambda record: not record["name"].startswith(("canopen.lss", "cia402")))
    logger.add(sys.stderr, level="WARNING", filter=lambda record: record["name"].startswith(("canopen.lss", "cia402")))

    
    parser = argparse.ArgumentParser(description="LED testing script.")
    add_dm_shared_arguments(parser)
    parser.add_argument("--rail-speed",type=int,required=True,help="Maximum rails speed 1000 to 4000")
    parser.add_argument("--image-folder",type=str ,required=True,help="destination folder for the images")
                        
    args = parser.parse_args()
    
    rail_speed=args.rail_speed
    image_folder=args.image_folder
    interface=args.interface


    dm_list=dm_list=get_labels(args)
            
        
    logger.info(f"There are {len(dm_list)} codes:")
    cnt = 1
    for label in dm_list:
        pos = label["pos_rail"]
        label_str=label["label"]
        print(f"{cnt} - {label_str} at rail position {pos:.0f} mm")
        cnt += 1


    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    dm=AllcanDm(network,args)
    rail=Rail(network)
    
    label=dm_list[0]
    
    logger.info(f"Send camera to label {label['label']} at {label['pos_rail']} - we need a target for distance measurement")
    rail.frame_move(label["pos_rail"])  
    dm.set_led(dm.get_led()-1)  
    dm.set_led(dm.get_led()+1)  
    logger.info(f"LED={dm.get_led()}")
    time.sleep(5)
    dm.node.nmt.state = "OPERATIONAL"
        
    label_1000=None
    for label in dm_list:
        if label_1000 is None:
            label_1000=label
        if(abs(label["pos_rail"]-1000)<abs(label_1000["pos_rail"]-1000)):
            label_1000=label

    count=0
    while True:
        logger.info(f"Using Label {label_1000['label']}")
        rail.frame_servo.save_pp_mode_target_velocity(rail_speed)

        dm.node.sdo["Get Image"]["Encoded String Filter"].raw=label_1000['label']
        dm.node.sdo["Get Image"]["Save in buffer"].raw=count #gets the first image captured

        rail.frame_move(2000)    

        if dm.node.sdo["Get Image"]["Image size bytes"].raw==0:
            logger.info("Image not captured!")
            rail.frame_move( 0)
            break
        else:            
            filename=f"{image_folder}/image_{count}_{rail_speed}mm_s.pgm"
            #network.sync.stop()
            dm.node.nmt.state = 'PRE-OPERATIONAL'    
            rail.frame_servo.canopen_node.nmt.state='PRE-OPERATIONAL'   
            time.sleep(0.1)
            dm.read_pgm_image(filename,already_requested=True, use_block_transfer=True)
            dm.node.nmt.state = 'OPERATIONAL'
            rail.frame_servo.canopen_node.nmt.state='OPERATIONAL'   
            time.sleep(0.1)
            #network.sync.start(SYNC_TIME)
            logger.info(f"Image captured and saved in {filename}")
            count+=1

        rail.frame_move( 0)    
    
    network.disconnect()
    logger.info("End")


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
