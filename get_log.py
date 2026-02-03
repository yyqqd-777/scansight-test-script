import canopen
import time
import argparse
import sys
import logging
from loguru import logger
from shared import AllcanDm, add_dm_shared_arguments


def main():
    logging.getLogger('canopen').setLevel(logging.WARNING)
    logger.remove()
    logger.add(sys.stderr, level="INFO", filter=lambda record: not record["name"].startswith(("canopen.lss", "cia402")))
    logger.add(sys.stderr, level="WARNING", filter=lambda record: record["name"].startswith(("canopen.lss", "cia402")))

    parser = argparse.ArgumentParser(description='DataMatrix decoding script.')
    parser.add_argument('--interface', type=str, required=True, help='Canbus interface (ex. can0)')
    parser.add_argument('--node_id', type=int, required=True, help='Node ID')
    parser.add_argument('--log-type', type=str, required=True, choices=['bootloader', 'app'], help='Log type must be either "bootloader" or "app"')
    parser.add_argument('--block-transfer', type=int, required=True, help='Use block transfer 0/1')
    parser.add_argument('--eds-filename', type=str, required=True, help='eds file')
    parser.add_argument('--log-number', type=int, required=False, default=-1, help='0 most recent, if not present, then will not download logs')
    parser.add_argument('--destination-folder', type=str, required=True, help='destination folder')
    args = parser.parse_args()

    interface=args.interface
    eds_filename=args.eds_filename
    block_transfer= not (args.block_transfer==0)
    log_type=args.log_type
    log_number=args.log_number
    destination_folder=args.destination_folder
    
    

    logger.info("Start")
    network = canopen.Network()
    network.connect(channel='can0', bustype='socketcan')
    dm=AllcanDm(network,args, force_reset = False)
    # dm.node.nmt.state = 'PRE-OPERATIONAL'
    
    num_logs_bootloader=dm.node.sdo["Get Log"]["Bootloader # Logs"].raw
    num_logs_app=dm.node.sdo["Get Log"]["App # Logs"].raw

    

    logger.info(f"log_type={log_type} ")
    if(log_number<0):
        logger.warning(f"no log number requested")
    else:
        logger.info(f"requesting log_number={log_number}")

    logger.info(f"Total bootloader logs: {num_logs_bootloader} , Total app logs {num_logs_app}")

    if(log_number>=0):    
    
        
        logger.info(f"Requesting {log_type} log ")
        if log_type=="app":
            dm.node.sdo["Get Log"]["Request App Log"].raw=log_number        
        else:
            dm.node.sdo["Get Log"]["Request Bootloader Log"].raw=log_number
        

        
        t0 = time.time()    
        with dm.node.sdo["Get Log"]["Read Log"].open('rb', block_transfer=block_transfer) as infile:
            log_data = infile.read()
        t1 = time.time()

        dt = t1 - t0
        logger.info(f"Total bytes: {len(log_data)} Total time = {dt:.2f}s, Data rate = {len(log_data) / dt:.2f} bytes/s")

        base_filename=log_type
        if log_number == 0:
            filename =f"{base_filename}.log"
        else:
            filename= f"{base_filename}.{log_number}.log"

        full_filename=f"{destination_folder}/{filename}"
        with open(full_filename, 'wb') as outfile:
            outfile.write(log_data)

        logger.info(f"log saved under {filename}")
    


    
    
    
    network.disconnect()
    logger.info("End")

if __name__ == '__main__':
    main()
    
