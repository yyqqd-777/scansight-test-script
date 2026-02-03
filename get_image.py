import canopen
import time
import argparse
import os
import sys
import threading
from loguru import logger
import subprocess
from  shared import AllcanDm,add_dm_shared_arguments ,SYNC_TIME,Rail


def decode_datamatrix(filename):
    """
    Decodes a DataMatrix barcode from an image file using ZXingReader.

    Args:
        filename (str): The path to the image file.

    Returns:
        dict or None: A dictionary containing the DataMatrix information if found, or None otherwise.
    """
    try:
        # Run the ZXingReader command
        result = subprocess.run(
            ['ZXingReader', filename],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=True
        )
        output = result.stdout.strip()

        # Check if no barcode was found
        if "No barcode found" in output:
            return None

        # Parse the output into a dictionary
        data = {}
        for line in output.splitlines():
            # Ignore empty lines
            if not line.strip():
                continue
            # Split the line into key and value
            if ':' in line:
                key, value = line.split(':', 1)
                data[key.strip()] = value.strip()
            else:
                continue

        return data

    except subprocess.CalledProcessError as e:
        # Handle errors (e.g., file not found, command not found)
        print(f"Error decoding DataMatrix: {e}")
        return None



def main():
    logger.remove()
    logger.add(sys.stdout, level="INFO")
    parser = argparse.ArgumentParser(description='DataMatrix decoding script.')

    add_dm_shared_arguments(parser)
    parser.add_argument('--filename', type=str, required=True, help='Output image filename')
    parser.add_argument('--block-transfer', type=int, required=True, help='Use block transfer 0/1')    
    parser.add_argument('--has-rail', type=int, required=True, default=1, help='Has rail 0 = no, otherwise, yes?')
    parser.add_argument('--rail_position', type=int, default=1050,
                        help='Rail position in mm (0-2000, default: 1050)')
    
    args = parser.parse_args()

    interface=args.interface
    node_id = args.node_id
    eds_filename = args.eds_filename
    
    filename = args.filename
    rail_position = args.rail_position
    block_transfer= not (args.block_transfer==0)
    has_rail=not (args.has_rail==0)

    print(f"Has rail={has_rail}")
    print(f"Use block transfer={block_transfer}")


    logger.info("Start")
    network = canopen.Network()
    network.connect(channel=interface, bustype='socketcan')
    dm=AllcanDm(network,args)
    
    
    if has_rail:
        rail=Rail(network)
        rail.frame_move(0)
        rail.frame_move(rail_position)
        time.sleep(0.5)        
        print("Arrived at position")



    dm.node.nmt.state = 'PRE-OPERATIONAL'
    dm.read_pgm_image(filename,already_requested=False,use_block_transfer=block_transfer)

    datamatrix_info = decode_datamatrix(filename)

    if datamatrix_info is not None:
        print("DataMatrix found:")
        for key, value in datamatrix_info.items():
            print(f"{key}: {value}")
    else:
        print("No DataMatrix found in the image.")

    network.disconnect()
    logger.info("End")

if __name__ == '__main__':
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
