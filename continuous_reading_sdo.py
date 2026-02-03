import canopen
import time
import argparse
import sys
from loguru import logger
from datetime import datetime
from shared import AllcanDm, add_dm_shared_arguments, SYNC_TIME

def main():
    # Initialize logger
    logger.remove()

    parser = argparse.ArgumentParser(description="DataMatrix continuous reading script.")
    add_dm_shared_arguments(parser)
    parser.add_argument(
        '--to-logfile',
        action='store_true',
        help='Send log output to a file instead of stdout'
    )

    args = parser.parse_args()
    node_id = args.node_id
    eds_filename = args.eds_filename
    interface = args.interface

    if args.to_logfile:
        # Set up logging to a file with a timestamp to prevent overwriting
        log_filename = f"temperature_test_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        logger.add(
            log_filename,
            level="INFO",
            rotation="10 GB",
            retention="100 days",
            compression="zip",
            format="{time} - {level} - {message}"
        )
        print(f"Logging to file: {log_filename}")
    else:
        # Set up logging to stdout
        logger.add(
            sys.stdout,
            level="INFO",
            format="{time} - {level} - {message}"
        )

    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    node = network.add_node(node_id, eds_filename)
    dm = AllcanDm(network, args)

    # Log device information
    logger.info(
        f"ALLCAN DM at node {dm.node_id} / hardware: {dm.version} / version: {dm.version} / S/N: 0x{dm.serial_number:x}"
    )

    # Get and log configuration
    config = dm.get_config_dm()
    logger.info(
        f"ALLCAN-DM config: exposure: {config['exposure']} / LED: {config['led']} / threshold: {config['threshold']} "
        f"/ dm cells: {config['dm_size']} / dm size mm: {config['dm_size_mm']} / nominal distance mm: {config['nominal_distance_mm']}"
    )

    dm.node.nmt.state = "OPERATIONAL"

    try:
        while True:
            try:
                reading = dm.get_dm_reading_sdo()
                logger.info(
                    f"Status: {reading['status']} Label: {reading['label']} px: {reading['x_px']} , py: {reading['y_px']} , "
                    f"px_mm: {reading['x_mm']:.1f} , py_mm: {reading['y_mm']:.1f} , angle: {reading['angle']:.2f}"
                )
            except KeyboardInterrupt:
                break
            except Exception as e:
                logger.error(f"Error reading data: {e}")
            time.sleep(0.01)
    except KeyboardInterrupt:
        pass
    finally:
        network.disconnect()
        logger.info("End")

if __name__ == "__main__":
    main()
