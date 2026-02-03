import canopen
import time
import os
import zlib
import struct
import argparse
import sys
from loguru import logger
from  shared import AllcanDm


def main():
    logger.remove()
    logger.add(sys.stdout, level="WARNING")
    parser = argparse.ArgumentParser(description="Firmware update tool")
    parser.add_argument('--interface', type=str, default='can0', help='CAN interface (default: can0)')
    parser.add_argument('--node_id', type=int, default=0x04, help='Node ID (default: 0x04)')
    parser.add_argument('--firmware-mode', type=str,required=True, choices=['single', 'confirmed'],  help='Firmware mode: single or confirmed (default: single)')
    parser.add_argument('--eds-filename', type=str, required=True, help='Path to the EDS file')
    parser.add_argument('--firmware-path', type=str, required=True, help='Path to the firmware file')
    parser.add_argument('--threshold', type=int, default=2350, help='')
    parser.add_argument('--led', type=int, default=10, help='')
    parser.add_argument('--exposure', type=int, default=300, help='')
    parser.add_argument('--dm_size_mm', type=int, default=23, help='')
    parser.add_argument('--dm_size', type=int, default=16, help='')
    parser.add_argument('--nominal_distance', type=int, default=100, help='')
    
    args = parser.parse_args()
    node_id=args.node_id
    interface=args.interface
    eds_filename=args.eds_filename
    firmware_path=args.firmware_path
    firmware_mode=args.firmware_mode


    # Check if firmware file exists
    if not os.path.isfile(firmware_path):
        print(f"Error: Firmware file '{firmware_path}' does not exist.")
        raise FileNotFoundError(f"Firmware file '{firmware_path}' not found.")

    network = canopen.Network()
    network.connect(channel=interface, bustype='socketcan')
    dm=AllcanDm(network,args,force_reset=False,bare_minimum=True)
    dm.ota(firmware_path,firmware_mode)
    time.sleep(2)
    network.disconnect()


if __name__ == '__main__':
    main()