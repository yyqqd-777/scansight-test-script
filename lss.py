import argparse
import os
import time
import canopen
from  shared import AllcanDm
from loguru import logger
import logging

# Network settings
RESET_STATE = "RESET"
NEW_NODE_ID = 0x10







def main():    
    logging.getLogger('canopen').setLevel(logging.WARNING)

    parser = argparse.ArgumentParser(description="LSS test tool")
    
    parser.add_argument("--interface", type=str, default="can0", help="CAN interface (default: can0)")
    parser.add_argument("--node_id", type=int, default=0x04, help="Original Node ID (default: 0x04)")
    parser.add_argument("--new-node_id", type=int, default=0x04, help="New node id")
    parser.add_argument("--eds-filename", type=str, required=True, help="EDS filename")
    parser.add_argument("--permanent", type=int, required=True, help="1 makes permanent, 0 does not make permanent")
    parser.add_argument("--test", type=int, required=True, help="1 performs lss test (permanent must be 0!), 0 does not perform lss tests")
    args = parser.parse_args()
    
    interface=args.interface
    node_id = args.node_id
    eds_filename = args.eds_filename
    new_node_id=args.new_node_id
    permanent=args.permanent
    test=args.test
    

    # Check if EDS file exists


    
    
    
    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    dm = AllcanDm(network,args)

    if test:
        # this change the nodeid, and resets comm
        logger.info(f"Change from {node_id} to {new_node_id}, but do not save")
        dm.change_node_id(new_node_id, save=False)
        logger.info(f"Reset and check if reverts back to {node_id}")
        if not dm.reset():
            del network.nodes[new_node_id]
            dm=AllcanDm(network,args)
            logger.info(f"PASS: reverted back from {new_node_id} to {node_id}" )
        else:
            if dm.is_allcan_dm():
                logging.info(f"FAIL: node is still using {new_node_id}")
                network.disconnect()
                return -1
        
        dm.change_node_id(new_node_id, save=True)
        if not dm.reset():
            if dm.is_allcan_dm():
                logging.info(f"FAIL: could not find ALLCAN-DM ad node_id {new_node_id}")
                network.disconnect()
                return -1
        else:
            logger.info(f"PASS: we're still at  {new_node_id} after reset" )
        
        logger.info(f"changing back to {node_id}")
        dm.change_node_id(node_id, save=True)

        network.disconnect()
        logger.info(f"PASS: all LSS functions worked correctly" )
        return 0
    else:
        dm.change_node_id(new_node_id, save=True if permanent==1 else False)    

    network.disconnect()


if __name__ == "__main__":
    main()
