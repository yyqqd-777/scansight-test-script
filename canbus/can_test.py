#!/usr/bin/env python3
import canopen
import time
import sys

def main():
    # CAN interface configuration
    CAN_INTERFACE = 'can0'          # Change if your interface is different
    BITRATE = 1000000                # 1 Mbps; adjust if needed
    HEARTBEAT_TIMEOUT = 1000         # Heartbeat timeout in milliseconds

    # Initialize CANopen network
    network = canopen.Network()

    try:
        # Connect to the CAN interface
        print(f"Connecting to CAN interface '{CAN_INTERFACE}' with bitrate {BITRATE} bps...")
        network.connect(channel=CAN_INTERFACE, bustype='socketcan')
        print("Connection established.")

        # Send NMT Reset to all nodes
        print("Sending NMT Reset to all nodes...")
        network.send_message(0x0, [0x1, 0])
        time.sleep(1)  # Wait for nodes to process reset


    except KeyboardInterrupt:
        print("\nInterrupted by user. Exiting...")
    except Exception as e:
        print(f"An error occurred: {e}", file=sys.stderr)
    finally:
        # Disconnect from the network
        network.disconnect()
        print("Disconnected from CAN network.")

if __name__ == "__main__":
    main()
