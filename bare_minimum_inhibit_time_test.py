import canopen
import threading
import time

interface="can0"
node_id=4
eds_filename="tests/ALLCAN-DATAMATRIX.eds"

print(f"Open network")
nominal_distance_mm=50
network = canopen.Network()
network.connect(channel=interface, bustype="socketcan")

print(f"Add node {node_id}")
node = network.add_node(node_id, eds_filename)



print(f"Reset")
node.nmt.state = "RESET"
node.nmt.wait_for_heartbeat()

#node.sdo["TCPIP"]["broadcast image"].raw = 1
node.sdo["Sensor configuration"]["LED power control"].raw=8
node.sdo["Sensor configuration"]["Exposure"].raw=300


print(f"Pre-Operational")
node.nmt.state = "PRE-OPERATIONAL"

print(f"Read and clear TPDO")
node.tpdo.read()
for tpdo_num in range(1, 5):
    node.tpdo[tpdo_num].clear()

print(f"Set TPDO")
node.tpdo[1].add_variable("Sensor output", "Status")  # 1 byte
node.tpdo[1].add_variable("Sensor output", "Computation Time ms")# 1 byte
node.tpdo[1].add_variable("Sensor output", "Posx mm x10")  # 2 bytes
node.tpdo[1].add_variable("Sensor output", "Posy mm x10")  # 2 bytes
node.tpdo[1].add_variable("Sensor output", "Age ms")  # 1 byte

node.tpdo[2].add_variable("Sensor output", "Encoded string 0-7")

for tpdo_num in {1,2,3,4}:
    node.tpdo[tpdo_num].enabled = False

for tpdo_num in {1,2}:
    #node.tpdo[tpdo_num].trans_type = 1
    node.tpdo[tpdo_num].trans_type = 254
    node.tpdo[tpdo_num].inhibit_time=500*10 # 500 ms
    node.tpdo[tpdo_num].event_timer=1000 # 1000 ms
    node.tpdo[tpdo_num].enabled = True

# Save new configuration (node must be in pre-operational)
print(f"Save TPDOs")
node.tpdo.save()

print(f"Operational")
node.nmt.state = "OPERATIONAL"
#node.tpdo.start()    # Starts listening to incoming TPDOs

pdo_received_event = threading.Event()


t0=time.time()
last=t0
callback_cnt=0

def pdo_callback(map_object):
    global last
    global callback_cnt
    # This function is called every time the TPDO arrives.
    # map_object holds the updated variables.
    t=time.time()-t0
    dt=t-last 
    last=t
    if(callback_cnt<2):
        print(f"t={(t*1000):.1f} ms / dt= N/A ms TPDO1 received ")        
    else:
        print(f"t={(t*1000):.1f} ms / dt={(dt*1000):.1f} ms TPDO1 received ")
    callback_cnt+=1
    
    pdo_received_event.set()  # Signal that we've got a PDO

# Attach the callback to a TPDO channel (for example, TPDO1)
node.tpdo[1].add_callback(pdo_callback)

# Optionally, command the remote node to start operational
node.nmt.state = 'OPERATIONAL'

print("START!")
while time.time()-t0<10:
    if pdo_received_event.wait(timeout=5.0):
        pass
    else:
        print("Timed out waiting for TPDO.")
node.nmt.state = "PRE-OPERATIONAL"
print("END!")
node.nmt.state = "RESET"
node.nmt.wait_for_heartbeat()


print(f"Bye!")
network.disconnect()