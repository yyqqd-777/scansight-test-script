import canopen
import time
import argparse
import os
import sys
import threading
import logging
from loguru import logger




def send_sdo(node, index, subindex, data):
    try:
        # Convert the list of bytes to a bytearray
        data_bytes = bytearray(data)

        # Ensure data length does not exceed 8 bytes
        if len(data_bytes) > 8:
            print("Error: Data length exceeds 8 bytes.")
            return False

        # Send data using SDO write; will handle segmented transfer for more than 4 bytes
        node.sdo.download(index, subindex, data_bytes)
        print(f"Data {list(data_bytes)} sent to index 0x{index:04X}, subindex 0x{subindex:02X}")
        return True

    except Exception as e:
        print(f"Failed to send SDO: {e}")
        return False

def read_sdo(node, index, subindex):
    try:
        # Read data using SDO upload
        data_bytes = node.sdo.upload(index, subindex)
        print(f"Data read from index 0x{index:04X}, subindex 0x{subindex:02X}: {list(data_bytes)}")
        return list(data_bytes)

    except Exception as e:
        print(f"Failed to read SDO: {e}")
        return None



def main():
    logging.getLogger('canopen').setLevel(logging.WARNING)
    logger.remove()
    logger.add(sys.stderr, level="INFO", filter=lambda record: not record["name"].startswith(("canopen.lss", "cia402")))
    logger.add(sys.stderr, level="WARNING", filter=lambda record: record["name"].startswith(("canopen.lss", "cia402")))

    interface="can0"
    node_id=4
    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    network.sync.start(1)

    eds_filename="ALLCAN-DATAMATRIX.eds"
    node = network.add_node(node_id, eds_filename)
    logger.info("PRE-OPERATIONAL")
    node.nmt.state="PRE-OPERATIONAL"

    time.sleep(5)
    node.nmt.state="OPERATIONAL"
    logger.info(f"OPERATIONAL")


    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  40 00 18 01 00 00 00 00
    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  23 00 18 01 84 01 00 80
    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  2F 00 1A 00 00 00 00 00
    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  2F 00 1A 00 00 00 00 00
    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  23 00 1A 01 08 01 10 21
    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  23 00 1A 02 10 04 10 21
    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  23 00 1A 03 10 05 10 21
    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  23 00 1A 04 10 07 10 21
    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  2F 00 1A 00 04 00 00 00
    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  40 00 18 01 00 00 00 00
    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  23 00 18 01 84 01 00 00
    # 2024-10-30 16:32:58.638 | INFO |   can0  604   [8]  2F 00 18 02 01 00 00 00
    sdo_messages = [
        {"index": 0x1800, "subindex": 1, "data": [0x40, 0x00, 0x18, 0x01, 0x00, 0x00, 0x00, 0x00]},
        {"index": 0x1800, "subindex": 1, "data": [0x23, 0x00, 0x18, 0x01, 0x84, 0x01, 0x00, 0x80]},
        {"index": 0x1A00, "subindex": 0, "data": [0x2F, 0x00, 0x1A, 0x00, 0x00, 0x00, 0x00, 0x00]},
        {"index": 0x1A00, "subindex": 0, "data": [0x2F, 0x00, 0x1A, 0x00, 0x00, 0x00, 0x00, 0x00]},
        {"index": 0x1A00, "subindex": 1, "data": [0x23, 0x00, 0x1A, 0x01, 0x08, 0x01, 0x10, 0x21]},
        {"index": 0x1A00, "subindex": 2, "data": [0x23, 0x00, 0x1A, 0x02, 0x10, 0x04, 0x10, 0x21]},
        {"index": 0x1A00, "subindex": 3, "data": [0x23, 0x00, 0x1A, 0x03, 0x10, 0x05, 0x10, 0x21]},
        {"index": 0x1A00, "subindex": 4, "data": [0x23, 0x00, 0x1A, 0x04, 0x10, 0x07, 0x10, 0x21]},
        {"index": 0x1A00, "subindex": 0, "data": [0x2F, 0x00, 0x1A, 0x00, 0x04, 0x00, 0x00, 0x00]},
        {"index": 0x1800, "subindex": 1, "data": [0x40, 0x00, 0x18, 0x01, 0x00, 0x00, 0x00, 0x00]},
        {"index": 0x1800, "subindex": 1, "data": [0x23, 0x00, 0x18, 0x01, 0x84, 0x01, 0x00, 0x00]},
        {"index": 0x1800, "subindex": 2, "data": [0x2F, 0x00, 0x18, 0x02, 0x01, 0x00, 0x00, 0x00]},
        {"index": 0x1802, "subindex": 1, "data": [0x40, 0x02, 0x18, 0x01, 0x00, 0x00, 0x00, 0x00]},
        {"index": 0x1802, "subindex": 1, "data": [0x23, 0x02, 0x18, 0x01, 0x84, 0x03, 0x00, 0x80]},
        {"index": 0x1A02, "subindex": 0, "data": [0x2F, 0x02, 0x1A, 0x00, 0x00, 0x00, 0x00, 0x00]},
        {"index": 0x1A02, "subindex": 1, "data": [0x23, 0x02, 0x1A, 0x01, 0x40, 0x09, 0x10, 0x21]},
        {"index": 0x1A02, "subindex": 0, "data": [0x2F, 0x02, 0x1A, 0x00, 0x01, 0x00, 0x00, 0x00]},
        {"index": 0x1803, "subindex": 1, "data": [0x40, 0x03, 0x18, 0x01, 0x00, 0x00, 0x00, 0x00]},
        {"index": 0x1803, "subindex": 1, "data": [0x23, 0x03, 0x18, 0x01, 0x84, 0x04, 0x00, 0x80]},
        {"index": 0x1A03, "subindex": 0, "data": [0x2F, 0x03, 0x1A, 0x00, 0x00, 0x00, 0x00, 0x00]},
        {"index": 0x1A03, "subindex": 1, "data": [0x23, 0x03, 0x1A, 0x01, 0x40, 0x0A, 0x10, 0x21]},
        {"index": 0x1A03, "subindex": 0, "data": [0x2F, 0x03, 0x1A, 0x00, 0x01, 0x00, 0x00, 0x00]},
        {"index": 0x1803, "subindex": 2, "data": [0x2F, 0x03, 0x18, 0x02, 0x01, 0x00, 0x00, 0x00]}
    ]






    index=0x1800 #TPDO1
    current_cob_id = node.sdo[index][1].raw
    invalid_cob_id = current_cob_id | 0x80000000
    # Write the modified COB-ID back to the node
    node.sdo[index][1].raw = invalid_cob_id
    logger.info(f"Set PDO at index 0x{index:04X} as invalid (COB-ID: 0x{invalid_cob_id:08X})")


    pdo_mapping_index=0x1A00
    node.sdo[pdo_mapping_index][0].raw = 0x00
    logger.info(f"Set PDO mapping at index 0x{index:04X} as invalid by writing 0x00 to sub-index 0x00.")


    target_index=0x2110
    # Step 1: Clear existing mappings by writing 0x00 to sub-index 0
    node.sdo[pdo_mapping_index][0].raw = 0x00
    logger.info(f"Cleared existing mappings at index 0x{pdo_mapping_index:04X}")


    # Step 2: Calculate the mapping entry
    target_subindex=1
    bit_length=8
    mapping_entry = (target_index << 16) | (target_subindex << 8) | bit_length
    # Write the desired mapping to sub-index 1
    node.sdo[pdo_mapping_index][1].raw = mapping_entry
    logger.info(f"Mapped index 0x{target_index:04X}, sub-index {target_subindex}, {bit_length} bits at sub-index 1")

    target_subindex = 4
    bit_length = 16
    mapping_entry = (target_index << 16) | (target_subindex << 8) | bit_length
    # Write the desired mapping to sub-index 4
    node.sdo[pdo_mapping_index][2].raw = mapping_entry
    logger.info(f"Mapped index 0x{target_index:04X}, sub-index {target_subindex}, {bit_length} bits at sub-index 2")

    target_subindex = 5
    bit_length = 16
    mapping_entry = (target_index << 16) | (target_subindex << 8) | bit_length
    # Write the desired mapping to sub-index 4
    node.sdo[pdo_mapping_index][3].raw = mapping_entry
    logger.info(f"Mapped index 0x{target_index:04X}, sub-index {target_subindex}, {bit_length} bits at sub-index 3")

    target_subindex = 7
    bit_length = 16
    mapping_entry = (target_index << 16) | (target_subindex << 8) | bit_length
    # Write the desired mapping to sub-index 4
    node.sdo[pdo_mapping_index][4].raw = mapping_entry
    logger.info(f"Mapped index 0x{target_index:04X}, sub-index {target_subindex}, {bit_length} bits at sub-index 4")

    # Step 3: Set the number of mapped objects to 4
    node.sdo[pdo_mapping_index][0].raw = 0x04
    logger.info(f"Set number of mapped objects to 4 at index 0x{pdo_mapping_index:04X}")


    current_cob_id = node.sdo[index][1].raw
    valid_cob_id = current_cob_id & 0x7FFFFFFF
    node.sdo[index][1].raw = valid_cob_id
    logger.info(f"Set PDO at index 0x{index:04X} as valid (COB-ID: 0x{valid_cob_id:08X})")


    transmission_type=1
    node.sdo[index][2].raw = transmission_type
    logger.info(f"Set PDO at index 0x{index:04X} to transmit on every SYNC (transmission type: {transmission_type})")

    if True:
        time.sleep(5)
        # Step 1: Set TPDO3 to invalid by setting Bit 31 in the COB-ID
        index = 0x1802  # TPDO3 Communication Parameters
        current_cob_id = node.sdo[index][1].raw
        invalid_cob_id = current_cob_id | 0x80000000
        node.sdo[index][1].raw = invalid_cob_id
        logger.info(f"Set PDO at index 0x{index:04X} as invalid (COB-ID: 0x{invalid_cob_id:08X})")

        # Step 2: Clear existing mappings for TPDO3
        pdo_mapping_index = 0x1A02  # TPDO3 Mapping Parameters
        node.sdo[pdo_mapping_index][0].raw = 0x00
        logger.info(f"Set PDO mapping at index 0x{pdo_mapping_index:04X} as invalid by writing 0x00 to sub-index 0x00.")

        # Step 3: Configure the mapping for index 0x2110, sub-index 9 (64 bits wide)
        target_index = 0x2110
        target_subindex = 9
        bit_length = 64  # 64 bits (8 bytes)

        # Calculate the mapping entry
        mapping_entry = (target_index << 16) | (target_subindex << 8) | bit_length
        node.sdo[pdo_mapping_index][1].raw = mapping_entry
        logger.info(f"Mapped index 0x{target_index:04X}, sub-index {target_subindex}, {bit_length} bits at sub-index 1")

        # Step 4: Set the number of mapped objects to 1
        node.sdo[pdo_mapping_index][0].raw = 0x01
        logger.info(f"Set number of mapped objects to 1 at index 0x{pdo_mapping_index:04X}")

        # Step 5: Set TPDO3 to valid by clearing Bit 31 in the COB-ID
        valid_cob_id = current_cob_id & 0x7FFFFFFF
        node.sdo[index][1].raw = valid_cob_id
        logger.info(f"Set PDO at index 0x{index:04X} as valid (COB-ID: 0x{valid_cob_id:08X})")

        # Step 6: Set the transmission type to 1 (every SYNC)
        transmission_type = 1
        node.sdo[index][2].raw = transmission_type
        logger.info(f"Set PDO at index 0x{index:04X} to transmit on every SYNC (transmission type: {transmission_type})")


        time.sleep(5)
        # Step 1: Set TPDO4 to invalid by setting Bit 31 in the COB-ID
        index = 0x1803  # TPDO4 Communication Parameters
        current_cob_id = node.sdo[index][1].raw
        invalid_cob_id = current_cob_id | 0x80000000
        node.sdo[index][1].raw = invalid_cob_id
        logger.info(f"Set PDO at index 0x{index:04X} as invalid (COB-ID: 0x{invalid_cob_id:08X})")

        # Step 2: Clear existing mappings for TPDO4
        pdo_mapping_index = 0x1A03  # TPDO4 Mapping Parameters
        node.sdo[pdo_mapping_index][0].raw = 0x00
        logger.info(f"Set PDO mapping at index 0x{pdo_mapping_index:04X} as invalid by writing 0x00 to sub-index 0x00.")

        # Step 3: Configure the mapping for index 0x2110, sub-index A (64 bits wide)
        target_index = 0x2110
        target_subindex = 0x0A
        bit_length = 64  # 64 bits (8 bytes)

        # Calculate the mapping entry
        mapping_entry = (target_index << 16) | (target_subindex << 8) | bit_length
        node.sdo[pdo_mapping_index][1].raw = mapping_entry
        logger.info(f"Mapped index 0x{target_index:04X}, sub-index {target_subindex}, {bit_length} bits at sub-index 1")

        # Step 4: Set the number of mapped objects to 1
        node.sdo[pdo_mapping_index][0].raw = 0x01
        logger.info(f"Set number of mapped objects to 1 at index 0x{pdo_mapping_index:04X}")

        # Step 5: Set TPDO4 to valid by clearing Bit 31 in the COB-ID
        valid_cob_id = current_cob_id & 0x7FFFFFFF
        node.sdo[index][1].raw = valid_cob_id
        logger.info(f"Set PDO at index 0x{index:04X} as valid (COB-ID: 0x{valid_cob_id:08X})")

        # Step 6: Set the transmission type to 1 (every SYNC)
        transmission_type = 1
        node.sdo[index][2].raw = transmission_type
        logger.info(f"Set PDO at index 0x{index:04X} to transmit on every SYNC (transmission type: {transmission_type})")





    time.sleep(10)
    return





    node.tpdo.read()



    logger.info("Clear TPDOs")
    #node.tpdo[1].clear()
    #node.tpdo[2].clear()
    node.tpdo[3].clear()
    #node.tpdo[4].clear()
    time.sleep(.1)
    logger.info("Add TPDO variables")
    #node.tpdo[1].add_variable("Sensor output", "Posx px")  # 2 bytes
    #node.tpdo[1].add_variable("Sensor output", "Posy px")  # 2 bytes
    #node.tpdo[1].add_variable("Sensor output", "Angle fine")  # 2 bytes
    #node.tpdo[1].add_variable("Sensor output", "Status")  # 1 bytes


    #node.tpdo[2].add_variable("Sensor output","Posx mm x10") # 2 bytes
    #node.tpdo[2].add_variable("Sensor output","Posy mm x10") # 2 bytes
    #node.tpdo[2].add_variable("Sensor output","Distance mm") # 2 bytes

    node.tpdo[3].add_variable("Sensor output", "Encoded string 0-7")
    node.tpdo[3].trans_type = 1
    node.tpdo[3].enabled = True

    #node.tpdo[4].add_variable("Sensor output", "Encoded string 8-15")

    #node.tpdo[1].trans_type = 1
    #node.tpdo[1].enabled = True

    # Save new configuration (node must be in pre-operational)
    logger.info("Save TPDOs")
    node.tpdo.save()
    time.sleep(.1)
    node.tpdo[3].add_callback(callback3)
    node.nmt.state="OPERATIONAL"
    time.sleep(.1)
    time.sleep(10)
    return



main()
