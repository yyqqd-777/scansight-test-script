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


    p1=970
    p2=1130
    move_to(p2)
    time.sleep(1)

    for i in range(0,10):
        move_to(p1)
        time.sleep(0.5)
        move_to(p2)
        time.sleep(0.5)
        # k=p2
        # while k>=p1:            
        #     move_to(k)               
        #     time.sleep(0.1)
        #     k=k-1
        # time.sleep(.5)
        # k =p1
        # while k<=p2:    
        #     move_to(k)   
        #     time.sleep(0.1)
        #     k=k+1
        # time.sleep(.5)
        
            

    move_to(0)
    

if __name__ == "__main__":

    main(4)
