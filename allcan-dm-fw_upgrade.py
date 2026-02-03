import canopen
import time
import threading
import os
import zlib
import struct




# Network settings
interface = 'can0'  # Interface name of the CAN interface
bitrate = 1000000    # CAN bus bitrate
node_id=0x04


  


def get_crc32_checksum(data):
    return zlib.crc32(data) & 0xFFFFFFFF


def prepare_firmware_package(filename):
    try:
        with open(filename, 'rb') as f:
            firmware_data = f.read()
    except IOError as e:
        print(f"Error reading firmware data: {e}")
        return None

    # Compute the CRC32 checksum of the firmware data
    crc32_checksum = get_crc32_checksum(firmware_data)

    # Pack the size of the firmware data as a 32-bit unsigned int in little-endian format
    data_size = len(firmware_data)
    packed_size = struct.pack('<I', data_size)  # '<I' specifies little-endian unsigned int

    # Pack the CRC32 checksum (4 bytes, as CRC32 checksums are 32 bits)
    packed_crc32 = struct.pack('<I', crc32_checksum)  # '<I' for 4 bytes in little-endian

    # Combine the packed size, packed CRC32 checksum, and the firmware data
    packed_data = packed_size + packed_crc32 + firmware_data
    
    return packed_data


 

FIRMWARE_FILE_INDEX = 0x1F50
FIRMWARE_CONTROL_INDEX = 0x1F51
FIRMWARE_TRIGGER_INDEX = 0x1F53

def send_firmware(node,filename):    
    # Read firmware file    
    firmware_data=prepare_firmware_package(filename)
    
    # Begin SDO transfer of the firmware file
    #node.sdo[FIRMWARE_FILE_INDEX][1].raw=firmware_data
    sent=False
    with node.sdo[FIRMWARE_FILE_INDEX][1].open('wb', size=len(firmware_data), block_transfer=False) as outfile:
        outfile.write(firmware_data)


def get_md5_checksum(file_path):
    # Initialize the MD5 hasher
    hasher = hashlib.md5()

    # Open the file in binary mode and read chunks to avoid using too much memory
    try:
        with open(file_path, 'rb') as file:
            chunk = file.read(8192)  # Read chunks of 8K bytes
            while chunk:
                hasher.update(chunk)
                chunk = file.read(8192)

        # Get the hexadecimal MD5 digest
        md5_checksum = hasher.hexdigest()
        return md5_checksum

    except IOError as e:
        print(f"Unable to open or read the file: {e}")
        return None
    


def main():
    global last_reading
    global node_id
    # Create a CAN network object
    network = canopen.Network()
    network.connect(channel=interface, bustype='socketcan', bitrate=bitrate)
  
    
    # time.sleep(0.1)
    # network.nmt.send_command(0x81)
    # time.sleep(0.1)

    #network.sync.start(0.01)
    #network.subscribe(callback=on_sync, can_id=0x80)    
    dm = network.add_node(node_id, 'ALLCAN-DATAMATRIX.eds')





    print(f"using node_id={node_id}")
    #vendor_id = dm.sdo[0x1018][1].raw
    # product_code = dm.sdo[0x1018][2].raw
    # revision_number = dm.sdo[0x1018][3].raw
    # serial_number = dm.sdo[0x1018][4].raw
    

    #print(f"vendor_id={vendor_id}")
    # print(f"product_code={product_code}")
    # print(f"revision_number={revision_number}")
    # print(f"serial_number={serial_number}")

    fw_file="./output/datamatrix"
    t0=time.time()    
    send_firmware(dm,fw_file)
    t1=time.time()
    #dm.sdo[FIRMWARE_CONTROL_INDEX][1].raw = 0x1  # single boot
    
    file_size = os.path.getsize(fw_file)
    print(f"File sent - {file_size} bytes, {file_size//(t1-t0)} bytes/s")

    dm.sdo[FIRMWARE_CONTROL_INDEX][1].raw = 0x80  # confirm


    print("restarting with new firmware as confirmed")
    dm.nmt.state="RESET"
    #network.nmt.send_command(0x81)


    
    # Disconnect from the network
    time.sleep(5)
    network.disconnect()


if __name__ == '__main__':
    main()
