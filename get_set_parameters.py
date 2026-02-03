import argparse
import logging
import os
import time
import copy

import canopen

# Network settings
BITRATE = 1000000

# Data type constants with CO_ prefix

CO_BOOLEAN = 0x0001  # Single bit value
CO_INTEGER8 = 0x0002  # 8-bit signed integer
CO_INTEGER16 = 0x0003  # 16-bit signed integer
CO_INTEGER24 = 0x0010  # 24-bit signed integer
CO_INTEGER32 = 0x0004  # 32-bit signed integer
CO_INTEGER40 = 0x0012  # 40-bit signed integer
CO_INTEGER48 = 0x0013  # 48-bit signed integer
CO_INTEGER56 = 0x0014  # 56-bit signed integer
CO_INTEGER64 = 0x0015  # 64-bit signed integer

CO_UNSIGNED8 = 0x0005  # 8-bit unsigned integer
CO_UNSIGNED16 = 0x0006  # 16-bit unsigned integer
CO_UNSIGNED24 = 0x0016  # 24-bit unsigned integer
CO_UNSIGNED32 = 0x0007  # 32-bit unsigned integer
CO_UNSIGNED40 = 0x0018  # 40-bit unsigned integer
CO_UNSIGNED48 = 0x0019  # 48-bit unsigned integer
CO_UNSIGNED56 = 0x001A  # 56-bit unsigned integer
CO_UNSIGNED64 = 0x001B  # 64-bit unsigned integer

CO_REAL32 = 0x0008  # 32-bit single precision floating point
CO_REAL64 = 0x0011  # 64-bit double precision floating point

CO_DOMAIN = 0x000F  # Large stream of data


logging.basicConfig(level=logging.INFO)


def reset_target(network, node_id, eds_path):
    try:
        node = network.add_node(node_id, eds_path)
        logging.info(f"Resetting node {node_id}")
        node.nmt.state = "RESET"
        t0=time.time()
        while time.time()-t0<10:
            time.sleep(1)
            try:
                vendor_id = node.sdo[0x1018][1].raw
                break
            except:
                pass
            time.sleep(1)
    except Exception as e:
        logging.error(f"Error resetting target: {e}")
    finally:
        if node_id in network.nodes:
            del network.nodes[node_id]


def get_node_data(network, node_id, eds_path):
    node = network.add_node(node_id, eds_path)
    try:
        vendor_id = node.sdo[0x1018][1].raw
        product_code = node.sdo[0x1018][2].raw
        version_code = node.sdo[0x1018][3].raw
        serial_number = node.sdo[0x1018][4].raw
        return {
            "vendor id": vendor_id,
            "product code": product_code,
            "version code": version_code,
            "serial number": serial_number,
        }
    except Exception as e:
        logging.error(f"Failed to get node data: {e}")
        return None
    finally:
        # Remove the node from the network's nodes dictionary
        if node_id in network.nodes:
            del network.nodes[node_id]


def check_if_node_exists(network, node_id, eds_path):
    node = network.add_node(node_id, eds_path)
    try:
        node.sdo[0x1018][1].raw  # Attempt to read Vendor ID
        return True
    except canopen.SdoCommunicationError:
        return False
    except Exception as e:
        logging.error(f"Error checking node existence: {e}")
        return False
    finally:
        # Remove the node from the network's nodes dictionary
        if node_id in network.nodes:
            del network.nodes[node_id]


def pretty_print_parameters(v):
    print("Sensor Configuration Parameters:\n")
    # Define the header for the table
    header = f"{'Subindex':<8} | {'Name':<50} | {'Value':<10} | {'Default':<10} | {'Data Type':<10} | {'Access':<6} | {'High Limit':<10} | {'Low Limit':<9}"
    print(header)
    print("-" * len(header))

    # Iterate over the sorted subindices
    for subindex in sorted(v.keys()):
        param = v[subindex]
        # Extract parameter details
        subidx = param.get("subindex")
        name = param.get("name")
        value = param.get("value")
        default = param.get("default")
        data_type = param.get("data_type")
        access_type = param.get("access_type")
        high_limit = param.get("high_limit")
        low_limit = param.get("low_limit")

        # Replace None with 'N/A' for safe formatting
        subidx = subidx if subidx is not None else "N/A"
        name = name if name is not None else "N/A"
        value = value if value is not None else "N/A"
        default = default if default is not None else "N/A"
        data_type = data_type if data_type is not None else "N/A"
        access_type = access_type if access_type is not None else "N/A"
        high_limit = high_limit if high_limit is not None else "N/A"
        low_limit = low_limit if low_limit is not None else "N/A"

        # Optionally, map data_type codes to names
        data_type_names = {
            1: "BOOLEAN",
            2: "INTEGER8",
            3: "INTEGER16",
            4: "INTEGER32",
            5: "UNSIGNED8",
            6: "UNSIGNED16",
            7: "UNSIGNED32",
            8: "REAL32",
            9: "VISIBLE_STRING",
            10: "OCTET_STRING",
            # Add other data types as needed
        }
        data_type_str = data_type_names.get(data_type, str(data_type))

        # Format and print each parameter's information
        line = f"{subidx:<8} | {name:<50} | {value:<10} | {default:<10} | {data_type_str:<10} | {access_type:<6} | {high_limit:<10} | {low_limit:<9}"
        print(line)


def read_all_parameters(node):
    sensor_config = node.sdo["Sensor configuration"]
    original = {}

    for subindex, entry in sensor_config.items():
        # we only what the ones we can change
        if not (entry.od.access_type == "rw" or entry.od.access_type == "wo"):
            continue
        item = {}
        item["index"] = entry.index
        item["subindex"] = subindex
        item["name"] = entry.name
        item["value"] = entry.raw
        item["high_limit"] = entry.od.max
        item["low_limit"] = entry.od.min
        item["data_type"] = entry.od.data_type
        item["default"] = entry.od.default
        item["access_type"] = entry.od.access_type
        original[subindex] = item
    return original


def create_new_values(original):
    ret = copy.deepcopy(original)

    signed_integer_types = {
        CO_INTEGER8,
        CO_INTEGER16,
        CO_INTEGER24,
        CO_INTEGER32,
        CO_INTEGER40,
        CO_INTEGER48,
        CO_INTEGER56,
        CO_INTEGER64,
    }

    unsigned_integer_types = {
        CO_UNSIGNED8,
        CO_UNSIGNED16,
        CO_UNSIGNED24,
        CO_UNSIGNED32,
        CO_UNSIGNED40,
        CO_UNSIGNED48,
        CO_UNSIGNED56,
        CO_UNSIGNED64,
    }

    for subindex, item in ret.items():
        name = item["name"]
        original_value = item["value"]
        high_limit = item["high_limit"]
        low_limit = item["low_limit"]
        data_type = item["data_type"]
        new_value = None

        if data_type in signed_integer_types or data_type in unsigned_integer_types:
            new_value = original_value + 1
            if high_limit is not None:
                if new_value == high_limit:
                    new_value = low_limit

        if data_type == CO_BOOLEAN:
            new_value = not original_value

        if new_value is None:
            print(f"type {data_type} not supported")
            raise
        item["value"] = new_value
    return ret


def write_values(entries, node):
    for subindex, item in entries.items():
        node.sdo[item["index"]][item["subindex"]].raw = item["value"]




def save_and_reset(network, eds_path, node, original):
    changed = create_new_values(original)
    write_values(changed,node)
    node.sdo[0x1010][1].raw = 0x65766173  # ASCII value of "SAVE"

    node = reset_and_wait(network, node, eds_path)
    after_reset=read_all_parameters(node)
    for subindex, item in original.items():
        if changed[subindex]["value"] != after_reset[subindex]["value"]:
            print(f"values were not retained after reset!")
            exit(-1)
    logging.info("Parameters were saved across reset")


def reset_and_wait(network, node, eds_path):    
    node_id = node.id
    if node.id in network.nodes:
        del network.nodes[node.id]
    
    reset_target(network, node_id, eds_path)
    node = network.add_node(node_id, eds_path)
    return node


def main():
    parser = argparse.ArgumentParser(description="LSS test tool")
    parser.add_argument("--interface", type=str, default="can0", help="CAN interface (default: can0)")
    parser.add_argument("--node_id", type=int, default=0x04, help="Original Node ID (default: 0x04)")
    parser.add_argument("--eds_path", type=str, required=True, help="Path to the EDS file")
    args = parser.parse_args()

    # Check if EDS file exists
    if not os.path.isfile(args.eds_path):
        logging.error(f"EDS file '{args.eds_path}' does not exist.")
        raise FileNotFoundError(f"EDS file '{args.eds_path}' not found.")

    node_id = 4  # args.node_id
    interface = "can0"  # args.interface
    eds_path = "/home/hil/allcan-dm/hc-datamatrix/tests/ALLCAN-DATAMATRIX.eds"  # args.eds_path)

    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan", bitrate=BITRATE)

    if not check_if_node_exists(network, node_id, eds_path):
        logging.error(f"Node ID {node_id} not found - aborting")
        return

    node_data = get_node_data(network, node_id, eds_path)
    print(f"node data={node_data}")

    node = network.add_node(node_id, eds_path)


    print("Reading original parameters")
    original = read_all_parameters(node)
    
    print("Reading default parameters")
    node.sdo[0x1011][3].raw = 0x64616F6C  # ASCII value of "LOAD"
    time.sleep(0.5)
    node=reset_and_wait(network, node, eds_path)    
    default = read_all_parameters(node)
    print("Default")
    pretty_print_parameters(default)

    new_param=create_new_values(default)
    write_values(new_param,node)
    print("new_param")
    pretty_print_parameters(new_param)
    
    
    node.sdo[0x1010][3].raw = 0x65766173  # ASCII value of "SAVE"
    
    time.sleep(0.5)
        

    

    node = reset_and_wait(network, node, eds_path)
    after_reset=read_all_parameters(node)
    print("after_reset")
    pretty_print_parameters(after_reset)

    for subindex, item in default.items():
        if new_param[subindex]["value"] != after_reset[subindex]["value"]:
            print(f"values were not retained after reset!")
            exit(-1)
    logging.info("Parameters were saved across reset")

    print("Reading default parameters")
    node.sdo[0x1011][3].raw = 0x64616F6C  # ASCII value of "LOAD"
    time.sleep(0.5)
    node=reset_and_wait(network, node, eds_path)    
    default_again = read_all_parameters(node)
    print("default_again")
    pretty_print_parameters(default_again)

    for subindex, item in default.items():
        if default_again[subindex]["value"] != default[subindex]["value"]:
            print(f"values were restored to default!")
            exit(-1)
    logging.info("Parameters were returned to original values")
    logging.info("Default values are ok")

    print("Writing back the original values and storing them")
    write_values(original,node)
    node.sdo[0x1010][3].raw = 0x65766173  # ASCII value of "SAVE"
    node = reset_and_wait(network, node, eds_path)    
    logging.info("All is back to original state")
    network.disconnect()


if __name__ == "__main__":
    main()
