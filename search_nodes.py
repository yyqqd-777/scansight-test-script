import canopen
import time
import argparse
import struct
import requests

# Define the URL
url = "http://10.0.5.217:8088/frame_move"


def move_to(pos):
    # Define the parameters
    if(pos<0):
        pos=0
    if (pos>2000):
        pos=2000

    params = {'position': pos}
    response = requests.get(url, params=params)
    

def read_pgm_image(node):
    # request to save the image
    node.sdo['Get Image.Save in buffer'].raw=1
    image_size_bytes=0
    while image_size_bytes==0:
        time.sleep(0.01)
        image_size_bytes=node.sdo['Get Image.Image size bytes'].raw
        
    # request to save the image
    image_w=node.sdo['Get Image.Image Width'].raw
    image_h=node.sdo['Get Image.Image Height'].raw

    num_pixels = image_w *image_h

    print(f"image requested")
    print(f"image size  = {image_size_bytes} bytes")
    print(f"image res  = {image_w} W x {image_h} H")

    t0=time.time()

    #
    #with  dm.sdo["Get Image"]["Image Data"].open('rb', block_transfer=True) as image_data_file_like:
    #  image_data= image_data_file_like.read()  # Read all data using block transfer
     
    with node.sdo['Get Image.Image Data'].open('rb',block_transfer=True) as infile:
        image_data = infile.read()
    t1=time.time()

    dt=t1-t0
    print(f"total time={dt} data rate={image_size_bytes//dt} bytes/s")
        

    
    # Save the PGM file
    with open('image.pgm', 'wb') as pgm_file:
       # Write the PGM header
       pgm_file.write(b'P5\n')  # PGM format
       pgm_file.write(f'{image_w} {image_h}\n'.encode())  # Width and height
       pgm_file.write(b'255\n')  # Maximum pixel value       
       # Write the image data
       pgm_file.write(image_data)
    

cnt=0
angles=[]
x_px=[]
y_px=[]

def tpdo_callback(message):
    global cnt
    global angles
    
    # Extract values from the TPDO
    x_position_px = message["Sensor output.Posx px"].raw
    y_position_px = message["Sensor output.Posy px"].raw
    status = message["Sensor output.Status"].raw            
    #angle_fine = message["Sensor output.Angle fine"].raw / 100.0
    angle = message["Sensor output.Angle"].raw
    
    if status:
        # print(f'{message.name} received')
        # for var in message:
        #     print(f'{var.name} = {var.raw}')

        cnt+=1
        angles.append(angle)
        x_px.append(x_position_px)
        y_px.append(y_position_px)
        #print(f"({x_position_px}, {y_position_px}) pixels {angle_fine} degrees")



def get_window(node):
    p=950
    move_to(p)
    time.sleep(1)
    cnt0=cnt
    while cnt==cnt0:
        p=p+1
        move_to(p)
        time.sleep(0.5)
    pmin=p

    p=1150
    move_to(p)
    time.sleep(1)
    cnt1=cnt
    while cnt==cnt1:
        p=p-1
        move_to(p)
        time.sleep(0.5)
    
    pmax=p
    print(f"effective window = {pmin} - {pmax} - total={pmax-pmin}")
    move_to(0)


    


def main(node_id):
    global angles 
    global cnt
    global x_px
    global y_px
    # Setup CAN interface
    network = canopen.Network()
    network.connect(channel='can0', bustype='socketcan')

    # Add node using an optional EDS file for better object dictionary access
    node = network.add_node(node_id, "ALLCAN-DATAMATRIX.eds")

    # Reset the node communications to ensure clean slate for PDO configuration
    #node.nmt.state = "RESET COMMUNICATION"
    #node.nmt.state = "RESET"
    #time.sleep(10)  # wait for the node to reset communications
    #network.disconnect()
    #return

    node.nmt.state = 'PRE-OPERATIONAL'
    time.sleep(.1)
    move_to(0)
    
    node.tpdo.read()
    
    node.tpdo[1].clear()
    node.tpdo[2].clear()
    node.tpdo[3].clear()
    node.tpdo[4].clear()

    #node.tpdo[1].add_variable("Sensor output.Posx px",0) # 2 bytes    
    #node.tpdo[1].add_variable("Sensor output.Posy px",0) # 2 bytes
    #node.tpdo[1].add_variable('Sensor output.Angle fine',0) # 2 bytes
    #node.tpdo[1].add_variable('Sensor output.Status',0) # 1 bytes
    node.tpdo[1].add_variable(0x2110,4)
    node.tpdo[1].add_variable(0x2110,5)
    node.tpdo[1].add_variable(0x2110,6)
    node.tpdo[1].add_variable(0x2110,1)
    
    
    node.tpdo[1].trans_type = 1
    node.tpdo[1].enabled = True
   
    # node.tpdo[2].add_variable('Sensor output.Posx mm',0) # 2 bytes
    # node.tpdo[2].add_variable('Sensor output.Posy mm',0) # 2 bytes
    # node.tpdo[2].add_variable('Sensor output.Distance mm',0) # 2 bytes    
    # node.tpdo[2].trans_type = 1
    # node.tpdo[2].enabled = True
   
    # node.tpdo[3].add_variable('Sensor output.Encoded string short',0)
    # node.tpdo[3].trans_type = 1
    # node.tpdo[3].enabled = True
   

    # Save new configuration (node must be in pre-operational)
    node.tpdo.save()
    node.tpdo[1].add_callback(tpdo_callback)
    time.sleep(0.1)

    node.sdo[0x2111][12].raw=25 # LED
    time.sleep(10)
    node.nmt.state = 'OPERATIONAL'
    network.sync.start(.01)    
    time.sleep(0.1)
    #get_window(node)


    p1=970
    p2=1130
    move_to(p2)
    time.sleep(1)

    for i in range(0,1):
        cnt=0        
        k=p2
        while k>=p1:
            move_to(k)               
            k=k-1
        #move_to(p1)        
        time.sleep(.5)
        print(f"pass {i} cnt forwards={cnt} ") #angles={angles} x_px={x_px} y_px={y_px}")
        cnt=0        

        k =p1
        while k<=p2:    
            move_to(k)   
            k=k+1
    
        #move_to(p2)
        time.sleep(.5)
        print(f"pass {i} cnt backwards={cnt} ") #angles={angles} x_px={x_px} y_px={y_px}")
        
            

    move_to(0)
    print(f"angles={angles}")
    print(f"x_px={x_px}")
    
    
    if False:
        
        try:

            fov_h=node.sdo["Sensor configuration.FOV-H"].raw
            fov_v=node.sdo["Sensor configuration.FOV-V"].raw
            res_h=node.sdo["Sensor configuration.Image size H px"].raw
            res_v=node.sdo["Sensor configuration.Image size V px"].raw
            datamatrix_type=node.sdo["Sensor configuration.Datamatrix type"].raw
            datamatrix_size=node.sdo["Sensor configuration.Datamatrix size mmx10"].raw
            convolution_threshold=node.sdo["Sensor configuration.Convolution threshold"].raw
            exposure_time=node.sdo["Sensor configuration.Exposure"].raw
            nominal_target_distance=node.sdo["Sensor configuration.Nominal distance mm"].raw
            led_power_setting=node.sdo["Sensor configuration.LED power control"].raw
            print(f"FOV-H={fov_h} degrees, FOV-V={fov_v} degrees")
            print(f"RES-H={res_h} px, RES-V={res_v} px")
            print(f"Datamatrix expected to have {datamatrix_type} cells, datamatrix size {datamatrix_size} mm")
            print(f"Convolution threshold={convolution_threshold}, exposure time {exposure_time}, LED power setting {led_power_setting}")
            print(f"Nominal target distance={nominal_target_distance} mm (used if initialization using VL53 fails)")

            

            node.sdo["Sensor configuration.LED power control"].raw=10 #20  is very bright! #25 cause the PWM to lock up #30 caused to reboot
            node.sdo["Sensor configuration.Convolution threshold"].raw=2300
            node.sdo["Sensor configuration.Datamatrix size mmx10"].raw=23
            node.sdo["Sensor configuration.FOV-H"].raw=67
            node.sdo["Sensor configuration.FOV-V"].raw=55

            time.sleep(5)


            # led_power_setting=node.sdo["Sensor configuration.LED power control"].raw
            # print(f"Convolution threshold={convolution_threshold}, exposure time {exposure_time}, LED power setting {led_power_setting}")





            i=0
            while i<100:
                node.tpdo[1].wait_for_reception()
                node.tpdo[2].wait_for_reception()
                node.tpdo[3].wait_for_reception()
                x_position_px = node.tpdo[1]['Sensor output.Posx px'].raw
                y_position_px = node.tpdo[1]['Sensor output.Posy px'].raw
                status = node.tpdo[1]['Sensor output.Status'].raw
                angle_fine=node.tpdo[1]['Sensor output.Angle fine'].raw/100.0
                x_position_mm = node.tpdo[2]['Sensor output.Posx mm'].raw
                y_position_mm = node.tpdo[2]['Sensor output.Posy mm'].raw
                code=node.tpdo[3]['Sensor output.Encoded string short'].raw            
                code_bytes = struct.pack('<Q', code)  # '<Q' means little-endian 64-bit unsigned integer
                code_str = code_bytes.decode('utf-8').rstrip('\x00')  # Strip null terminators
                print(f"Status:{status} -  {x_position_px} , {y_position_px}) pixels , ({x_position_mm} , {y_position_mm}) mm,  angle = {angle_fine} degrees - code: {code_str}")
                i=i+1


            #node.sdo[0x1010][3].raw=0x65766173 #(ASCII "save")

            encoded_string=node.sdo["Encoded String"].raw
            print(f"string= {encoded_string}")
            #network.sync.stop() 
            node.nmt.state = 'PRE-OPERATIONAL'
            read_pgm_image(node)
            node.nmt.state = 'OPERATIONAL'
            #network.sync.start(.01)
            print("waiting 30s")
            time.sleep(30)
            print("bye")
            

            

            
            

        except KeyboardInterrupt:
            print("Interrupted by user.")        
        
        finally:
            # Stop SYNC transmission and disconnect
            node.nmt.state="RESET"
            network.sync.stop()
            network.disconnect()
    
    network.sync.stop()
    network.disconnect()
    

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='Process node settings on CAN network.')
    parser.add_argument('node_id', type=int, help='Node ID of the CAN device')
    args = parser.parse_args()

    main(args.node_id)
