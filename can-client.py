import canopen
import time
import numpy as np
#import matplotlib.pyplot as plt
import threading
#import cv2
import os
import zlib
import struct




# Network settings
interface = 'can0'  # Interface name of the CAN interface
bitrate = 1000000    # CAN bus bitrate
node_id=0x04




def init_pdo(dm):
        dm.tpdo.read()
        dm.tpdo[1].clear()
        dm.tpdo[1].add_variable("Sensor output","Status") #1
        dm.tpdo[1].add_variable("Sensor output","Angle") #1+2
        dm.tpdo[1].add_variable("Sensor output","Posx px")#1+2+2
        dm.tpdo[1].add_variable("Sensor output","Posy px")#1+2+2+2
        dm.tpdo[1].add_variable("Sensor output","Distance mm") #1+2+2+2+1=8
        dm.tpdo[1].trans_type = 1
        dm.tpdo[1].enabled = True
        dm.tpdo[2].clear()
        dm.tpdo[2].add_variable("Sensor output","Encoded string short") #8 
        dm.tpdo[2].trans_type = 1
        dm.tpdo[2].enabled = True
        dm.tpdo[3].clear()
        dm.tpdo[3].add_variable("Sensor output","Status") #1
        dm.tpdo[3].add_variable("Sensor output","Angle fine") #1+2
        dm.tpdo[3].add_variable("Sensor output","Posx mm")#1+2+2
        dm.tpdo[3].add_variable("Sensor output","Posy mm")#1+2+2+2=7
        dm.tpdo[3].trans_type = 1
        dm.tpdo[3].enabled = True        
        dm.tpdo[4].clear()
        dm.tpdo[4].enabled = False
        dm.tpdo.save()


class DMReading:
   def __init__(self):  
      self.state=0    
      self.time1=0
      self.status=0
      self.angle=0
      self.angle_fine=0
      self.posx_mm=0
      self.poxy_mm=0
      self.posx_px=0
      self.posy_px=0
      self.h_mm=0
      self.data_short=0



last_reading=DMReading()
current_reading=None
data_lock = threading.Lock()


def callback_pdo1(msg):
  global last_reading
  global current_reading
  
  current_reading=DMReading()
  current_reading.posx_px= msg["Sensor output.Posx px"].raw
  current_reading.posy_px= msg["Sensor output.Posy px"].raw
  current_reading.status= msg["Sensor output.Status"].raw
  current_reading.angle=msg["Sensor output.Angle"].raw
  current_reading.h_mm=msg["Sensor output.Distance mm"].raw
  current_reading.time1=msg.timestamp
  current_reading.state=1

def callback_pdo2(msg):
  global last_reading
  global current_reading

  if current_reading.state!=1:
     current_reading.state=0
     return 
  
  if(msg.timestamp-current_reading.time1>0.01):
     current_reading.state=0
     return    
   
  #print(f'{msg.name} - timestamp: {msg.timestamp}')
  int_value = msg["Sensor output.Encoded string short"].raw
  bytes_value = int_value.to_bytes(8, byteorder='big')
  string_value = bytes_value.decode('ascii')
  current_reading.data_short=string_value
  current_reading.state=2
  
  

def callback_pdo3(msg):
  global last_reading
  global current_reading
  global data_lock

  if current_reading.state!=2:
     current_reading.state=0
     return 
  
  if(msg.timestamp-current_reading.time1>0.01):
     current_reading.state=0
     return    
  
  current_reading.posx_mm=msg["Sensor output.Posx mm"].raw
  current_reading.posy_mm=msg["Sensor output.Posy mm"].raw
  current_reading.angle_fine=msg["Sensor output.Angle fine"].raw
  with data_lock:
    last_reading=current_reading
  
  current_reading.state=0




  

start_processing = threading.Event()

def on_sync(can_id, message, timestamp):
    if can_id == 0x80:  # Assuming 0x80 is the CAN ID for Sync objects
        start_processing.set()


def print_sdo_values(node, index):
    # Retrieve the object dictionary entry for the specified index
    obj = node.object_dictionary[index]
    name=obj.name



    print(f"Index {obj.name} (0x{index:X}):")
    
    # Iterate over all subindices if it's a RECORD or ARRAY
    for subobj in obj.subindices.values(): 
        #print(f"value = node.sdo[0x{index:x}]['{subobj.name}'].raw")       
        value = node.sdo[index][subobj.name].raw
        # Check if the value is an integer and print accordingly
        if isinstance(value, int):
          print(f"  {subobj.name} (0x{subobj.subindex:X}) = {value} (0x{value:X})")
        else:
          print(f"  {subobj.name} (0x{subobj.subindex:X}) = {value}")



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

    with node.sdo[FIRMWARE_FILE_INDEX][1].open('wb', size=len(firmware_data), block_transfer=False) as outfile:
      outfile.write(firmware_data)

    #with  node.sdo[FIRMWARE_FILE_INDEX][1].open('wb', block_transfer=True) as fw_file_like:
    #  node.sdo[FIRMWARE_FILE_INDEX][1].write(firmware_data)      
    

    # Control index to finalize the firmware upload process (if needed)
    node.sdo[FIRMWARE_CONTROL_INDEX].raw = 0x1  # Example value, change as per your specification

    # Trigger the firmware update
    #node.sdo[FIRMWARE_TRIGGER_INDEX].raw = 0x64616F6C  # Typically 'load' in ASCII as hex

    print("Firmware sent.")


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
  
    try:
      vendor_id = 0x11
      product_code = 0x22
      revision_number = 0x33
      serial_number = 0x44

      network.lss.send_switch_state_global(network.lss.CONFIGURATION_STATE)

      # Use LSS to switch state selectively based on the identity
      ret_bool = network.lss.send_switch_state_selective(vendor_id, product_code,
                                                        revision_number, serial_number)   

   
      if ret_bool:
          print("Node successfully identified and selected via LSS")
          node_id = network.lss.inquire_node_id()          
          print(f"Current node id= {node_id}")      
          node_id=0x55
          print(f"New node id= {node_id}")      
          network.lss.configure_node_id(node_id)
          network.lss.configure_bit_timing(0)
          
          # 0 1000 kbps
          # 1 800 kbps
          # 2 500 kbps
          # 3 250 kbps
          # 4 125 kbps

          network.lss.configure_bit_timing(0)#1MBps
          ##network.lss.store_configuration()
          network.lss.send_switch_state_global(network.lss.WAITING_STATE)
         
          
      else:
          print("Failed to identify/select node via LSS")

    except Exception as e:
        print(f"An error occurred: {str(e)}")
        exit(1)

    

    time.sleep(0.1)
    network.nmt.send_command(0x82)
    time.sleep(0.1)

    #network.sync.start(0.01)
    #network.subscribe(callback=on_sync, can_id=0x80)    


    
    dm = network.add_node(node_id, 'ALLCAN-DATAMATRIX.eds')


    print("Checking if LSS was sucessful")
    dm = network.add_node(node_id, 'ALLCAN-DATAMATRIX.eds')




    print(f"using node_id={node_id}")
    vendor_id = dm.sdo[0x1018][1].raw
    product_code = dm.sdo[0x1018][2].raw
    revision_number = dm.sdo[0x1018][3].raw
    serial_number = dm.sdo[0x1018][4].raw
    

    print(f"vendor_id={vendor_id}")
    print(f"product_code={product_code}")
    print(f"revision_number={revision_number}")
    print(f"serial_number={serial_number}")


    dm.sdo[0x1011][1].raw=0x64616F6C #load defaults
    print_sdo_values(dm, 0x1018)
    print_sdo_values(dm, 0x2111)
    print_sdo_values(dm, 0x2116)
    dm.sdo[0x1010][1].raw = 0x65766173 #save 


    send_firmware(dm,"./datamatrix")
    
    exit(1)






    dm.sdo["Get Image"]["Save in buffer"].raw=1
    while (dm.sdo["Get Image"]["Image size bytes"].raw==0):
        print("Waiting..")
        time.sleep(0.01)

    data_size=dm.sdo["Get Image"]["Image size bytes"].raw
    print(f'Image size {data_size} bytes')

    
    #image_data=dm.sdo["Get Image"]["Image Data"].raw
    with  dm.sdo["Get Image"]["Image Data"].open('rb', block_transfer=True) as image_data_file_like:
      image_data= image_data_file_like.read()  # Read all data using block transfer
    print(f"Image data received! ({len(image_data)} bytes)")
    W=dm.sdo["Get Image"]["Image Width"].raw
    H=dm.sdo["Get Image"]["Image Height"].raw
    image_array = np.frombuffer(image_data, dtype=np.uint8).reshape((H, W))

    # Display the image
    cv2.imshow('Received Image', image_array)
    cv2.waitKey(5)  # Wait for a key press to close the window
    cv2.destroyAllWindows()

    # Save the image as a PGM file
    cv2.imwrite('received.pgm', image_array)


    dm.sdo["Commands"].raw=2 # restart camera and DM


    

    init_pdo(dm)

    dm.tpdo[1].add_callback(callback_pdo1)
    dm.tpdo[2].add_callback(callback_pdo2)
    dm.tpdo[3].add_callback(callback_pdo3)
    dm.nmt.state = 'OPERATIONAL'

   

    #dm.sdo["Sensor configuration"]["FOV-H"].raw=90
    #dm.sdo[0x2111][1].raw=90


   
    # Duration for data collection
    end_time = time.time() + 10  # collect for 10 seconds
    t0 = time.time()
    n = 0

    # Data storage
    angles, angles_fine, posx_pxs, posy_pxs = [], [], [], []
    ns,ts,hs = [],[],[]

    


    sent=False
    while time.time() < end_time:
      start_processing.wait()
      start_processing.clear()

      if end_time-time.time()<5 and not sent:
          sent=True
          dm.sdo[0x2111][1].raw=90
      reading=None
      with data_lock:
              reading=last_reading
              last_reading=None
      if reading is None:
          continue
      if True or reading.status & 0x01:
              # Append data
              ns.append(n)
              ts.append(time.time()-t0)
              angles.append(reading.angle)
              angles_fine.append(reading.angle_fine/100.0)
              posx_pxs.append(reading.posx_px)
              posy_pxs.append(reading.posy_px)
              hs.append(reading.h_mm)            
              n += 1


    fig, (ax1, ax2, ax3, ax4, ax5) = plt.subplots(5, 1, figsize=(10, 10))  # 5 subplots
    ax1.clear()
    ax1.plot(ts, angles, ts,angles_fine)
    ax1.set_title('Angle')
    ax1.set_ylabel('Angle')
            
    ax2.clear()
    ax2.stem(ts, angles_fine, use_line_collection=True)
    ax2.set_title('Fine Angle')
    ax2.set_ylabel('Fine Angle')

    ax3.clear()
    ax3.stem(ts, np.array(angles_fine) - np.array(angles), use_line_collection=True)
    ax3.set_title('Angle Difference')
    ax3.set_ylabel('Difference')
    
    ax4.clear()
    ax4.plot(posx_pxs, posy_pxs, linestyle="-",marker="x")
    ax4.axis('equal')  # Set the same scale for x and y
    ax4.set_title('Position XY')
    ax4.set_xlabel('Position X')
    ax4.set_ylabel('Position Y')

    ax5.clear()
    ax5.plot(ts, hs, linestyle="-")
    ax5.set_title('Distance (camera height)')
    ax5.set_xlabel('time [s]')
    ax5.set_ylabel('height [mm]')


    plt.pause(0.001)  # Pause to update the plots

    plt.show()  # Ensure the last plot is shown

    # Disconnect from the network
    network.disconnect()


if __name__ == '__main__':
    main()
