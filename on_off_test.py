#!/usr/bin/python3
import sys
import time
import os
import canopen
import time
import argparse
import sys
from loguru import logger
import threading
from shared import AllcanDm, add_dm_shared_arguments, SYNC_TIME,uint64_to_string





EDS_FILE = "allcan4.eds"
CHANNEL = "can1"
INTERFACE = 'socketcan'

RESET = 'RESET'
PRE_OPERATIONAL = 'PRE-OPERATIONAL'
OPERATIONAL = 'OPERATIONAL'

ALLCANDM_NODE = 0x0D


#sudo ip link set can0 txqueuelen 1000  # Increase TX buffer



def init_and_configure_node(network, node_id, eds_file):
    node = canopen.RemoteNode(node_id, eds_file)
    network.add_node(node)
    set_nmt_state_and_wait(node, RESET, PRE_OPERATIONAL)
    set_nmt_state_and_wait(node, OPERATIONAL, OPERATIONAL)
    return node


def set_nmt_state_and_wait(node, target_state, wait_for_state):
    node.nmt.state = target_state
    while node.nmt.state != wait_for_state:
        time.sleep(0.01)


def allcandm_power_cycle():    
    my_folder = os.path.dirname(os.path.abspath(__file__))
    node = init_and_configure_node(network, ALLCANDM_NODE, f"{my_folder}/{EDS_FILE}")
    node.sdo['Write output 8-bit'][1].raw = 0x00
    time.sleep(0.1)
    network[ALLCANDM_NODE].sdo['Write output 8-bit'][1].raw = 0xFF
    time.sleep(.1)

def allcandm_power_off():    
    network.nodes[ALLCANDM_NODE].node.sdo['Write output 8-bit'][1].raw = 0x00
    time.sleep(0.5)
    

def node_check(network,args,dm_info):
        try:            
            node_id=dm_info["node_id"]
            args.node_id=node_id        
            dm_info["abort"]=False
            dm_info["count_total"]+=1
            node= network.add_node(args.node_id, args.eds_filename)
            node.nmt.wait_for_heartbeat()  
            
            
            sensor_config = node.sdo["Sensor configuration"]
            sensor_config["Datamatrix type"].raw=args.dm_size
            sensor_config["Datamatrix size mmx10"].raw =args.dm_size_mm
            sensor_config["Convolution threshold"].raw =args.threshold
            sensor_config["Exposure"].raw =args.exposure
            sensor_config["Nominal distance mm"].raw =args.nominal_distance
            sensor_config["LED power control"].raw =args.led
            sensor_config["Ignore VL53"].raw =args.ignore_vl53
            node.sdo["TCPIP"]["broadcast image"].raw=args.broadcast           

                
            ret={}
            sensor_config = node.sdo["Sensor configuration"]
            ret["dm_size"]=sensor_config["Datamatrix type"].raw
            ret["dm_size_mm"]=sensor_config["Datamatrix size mmx10"].raw 
            ret["threshold"]=sensor_config["Convolution threshold"].raw 
            ret["exposure"]=sensor_config["Exposure"].raw 
            ret["nominal_distance_mm"]=sensor_config["Nominal distance mm"].raw 
            ret["led"]= sensor_config["LED power control"].raw 
            ret["ignore_vl53"]= sensor_config["Ignore VL53"].raw 
            ret["broadcast"]= node.sdo["TCPIP"]["broadcast image"].raw           
            for key in ret.keys():
                print (f"{key}: {ret[key]}")
            
            t0=time.time()
            while time.time()-t0<15:
                status=node.sdo["Sensor output"]["Status"].raw
                if status==0:
                    return
                time.sleep(1)

            logger.error(f"nodeid: {node_id} - decode error")
            dm_info["abort"]=True
        except Exception as e:
            logger(f"node_id: {node_id} exception: {e}")
            dm_info["abort"]=True
        return

            
       
def config_node(network,node_id,dm_info,args):
    node = network.add_node(node_id, eds_filename)    
    args.node_id=node_id
    dm = AllcanDm(network, args)   
    dm.config_dm()     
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
    dm_info["node_id"]=node_id
    dm_info["count_total"]=0
    dm_info["boot_error"]=0
    dm_info["decode_error"]=0
    dm_info["comm_error"]=0
    dm_info["abort"]=False



if __name__ == '__main__':

    print(">>>>>>>>>>>>>>>>>>>>>   ERROR: GET THE ONE FROM hil<<<<<<<<<<<<<<<<<<<<<<<<<<<")
    exit(0)

       # Initialize logger
    logger.remove()

    parser = argparse.ArgumentParser(description="DataMatrix continuous reading script.")
    add_dm_shared_arguments(parser)


    args = parser.parse_args()
    node_id = args.node_id
    eds_filename = args.eds_filename
    interface = args.interface

    format="{time} - {level} - {file}:{line} - {message}"
    logger.add(sys.stdout,level="INFO",format=format)


    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    
    allcandm_power_cycle()
    time.sleep(10)
    
    
    node_ids=[5,6,7]
    dms={}

    threads=[]
    for node_id in node_ids:
        dms[node_id]={}

        thread = threading.Thread(target=config_node, args=(network,node_id,dms[node_id],args))
        threads.append(thread)
        thread.start()

    # Wait for all threads to finish
    for thread in threads:
        thread.join()
        
    abort=False

    try:
        for i in range(0,1000):
        
            allcandm_power_cycle()
   
            threads=[]
            #def node_check(network,args,dm_info):
            for node_id in dms.keys():
                del network[node_id]
                thread = threading.Thread(target=node_check, args=(network,args,dms[node_id]))
                threads.append(thread)
                thread.start()

            # Wait for all threads to finish
            for thread in threads:
                thread.join()
    

            s=""
            for node_id in dms.keys():
                dm=dms[node_id]
                a=f'node_id: {node_id}:  total: {dm["count_total"]}  boot_error: {dm["boot_error"]} decode_error: {dm["decode_error"]} comm_error: {dm["comm_error"]}'
                s=f"{s}\n{a}"
            logger.warning(s)
            for node_id in dms.keys():
                if dms[node_id]["abort"]:
                    logger.info("Abort")
                    abort=True                
                    break
            if abort:
                break
            


                
    except KeyboardInterrupt:
        pass
    
    allcandm_power_off()    
    network.disconnect()
    logger.info("End")


    
