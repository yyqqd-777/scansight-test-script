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
    


    


def main(node_id):
 
    time.sleep(.1)
    move_to(0)
    
  
    p1=600
    p2=1400
    move_to(p2)
    time.sleep(1)

    # move_to(900)
    # for i in range(900,1100):
    #     move_to(i)
    #     time.sleep(.5)

    
    move_to(p2)        
    time.sleep(0.5)
    for i in range(0,100):
        move_to(p1)        
        time.sleep(.5)
        move_to(p2)
        time.sleep(.5)
        
            
    move_to(0)
    
    

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='Process node settings on CAN network.')
    parser.add_argument('node_id', type=int, help='Node ID of the CAN device')
    args = parser.parse_args()

    main(args.node_id)
