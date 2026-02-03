import canopen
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
node.sdo["Sensor configuration"]["LED power control"].raw=15
node.sdo["Sensor configuration"]["Exposure"].raw=600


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

print(f"Set on Sync")
for tpdo_num in range(1, 3):
    node.tpdo[tpdo_num].trans_type = 1
    #node.tpdo[tpdo_num].trans_type = 254
    node.tpdo[tpdo_num].enabled = True

# Save new configuration (node must be in pre-operational)
print(f"Save TPDOs")
node.tpdo.save()

print(f"Operational")
node.nmt.state = "OPERATIONAL"

print(f"Start sync")
network.sync.start(0.01)
print(f"Wait 15s")
time.sleep(15)
network.sync.stop()
node.nmt.state = "RESET"
node.nmt.wait_for_heartbeat()


print(f"Bye!")
network.disconnect()