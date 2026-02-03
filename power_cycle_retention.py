import canopen
import time
import argparse
import sys
from loguru import logger
from datetime import datetime
from shared import AllcanDm, add_dm_shared_arguments, SYNC_TIME


def uint64_to_string(value, byteorder='big', encoding='ascii'):
    byte_sequence = value.to_bytes(8, byteorder=byteorder)
    string_value = byte_sequence.decode(encoding, errors='ignore').strip('\x00')
    return string_value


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
    dm = AllcanDm(network, args)
    dm.start_tpdo_readings_no_callback()

    dm.node.store(1)
    print("Please reset in 5 seconds")
    time.sleep(15)
    del network[node_id]
    node =network.add_node(node_id,eds_filename)
    node.nmt.state="OPERATIONAL"

    ret={}
    sensor_config = node.sdo["Sensor configuration"]
    ret["dm_size"]=sensor_config["Datamatrix type"].raw
    ret["dm_size_mm"]=sensor_config["Datamatrix size mmx10"].raw 
    ret["threshold"]=sensor_config["Convolution threshold"].raw 
    ret["exposure"]=sensor_config["Exposure"].raw 
    ret["nominal_distance_mm"]=sensor_config["Nominal distance mm"].raw 
    ret["led"]= sensor_config["LED power control"].raw 
    ret["ignore_vl53"]= sensor_config["Ignore VL53"].raw 
    ret["operation_mode"]=sensor_config["Operation Mode"].raw
    ret["datamatrix_dense_offset"]=sensor_config["Dense Mode Vertical Offset"].raw
    ret["broadcast"]= node.sdo["TCPIP"]["broadcast image"].raw 

    for key in ret.keys():
        val=ret[key]
        print(f"{key}: {val}")

    return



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
    network.sync.start(0.01)
    dm.node.nmt.state = "OPERATIONAL"
    try:
        while True:
            try:
                dm.node.tpdo[4].wait_for_reception()
                reading={}
                reading['status']=dm.node.tpdo[1]["Sensor output.Status"].raw
                reading['label_0-7']=dm.node.tpdo[3]["Sensor output.Encoded string 0-7"].raw
                reading['label_8-15']=dm.node.tpdo[4]["Sensor output.Encoded string 8-15"].raw
                reading['x_px']=dm.node.tpdo[1]["Sensor output.Posx px"].raw
                reading['y_px']=dm.node.tpdo[1]["Sensor output.Posy px"].raw
                reading['x_mm']=dm.node.tpdo[2]["Sensor output.Posx mm x10"].raw/10
                reading['y_mm']=dm.node.tpdo[2]["Sensor output.Posy mm x10"].raw/10
                reading['distance_mm']=dm.node.tpdo[2]["Sensor output.Distance mm"].raw
                reading['angle']=dm.node.tpdo[1]["Sensor output.Angle fine"].raw/100
                reading['angle_zxing']=dm.node.tpdo[2]["Sensor output.Angle"].raw

                
                # Convert and decode
                label_0_7_str = uint64_to_string(reading['label_0-7'])[::-1]
                label_8_15_str = uint64_to_string(reading['label_8-15'])[::-1]
                reading['label'] = f"{label_0_7_str}{label_8_15_str}"


                                                

                logger.info(
                    f"Status: {reading['status']} Label: {reading['label']} distance: {reading['distance_mm']} mm  px: {reading['x_px']} , py: {reading['y_px']} , "
                    f"px_mm: {reading['x_mm']:.1f} , py_mm: {reading['y_mm']:.1f} , angle: {reading['angle']:.2f} angle-zxing: {reading['angle_zxing']}"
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
