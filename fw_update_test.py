import argparse
import subprocess
import canopen
import time

BITRATE = 1000000
RESET_STATE = "RESET"


def reset_target(interface, node_id, eds_path):
    network = canopen.Network()
    try:
        network.connect(channel=interface, bustype='socketcan', bitrate=BITRATE)
        node = network.add_node(node_id, eds_path)
        print(f"Resetting node {node_id}")
        node.nmt.state = RESET_STATE
        time.sleep(2)
    except Exception as e:
        print(f"Error resetting target: {e}")
    finally:
        network.disconnect()


def main():
    parser = argparse.ArgumentParser(description="Firmware upgrade test tool")
    parser.add_argument('--interface', type=str, default='can0', help='CAN interface (default: can0)')
    parser.add_argument('--node_id', type=int, default=0x04, help='Node ID (default: 0x04)')
    parser.add_argument('--eds_path', type=str, required=True, help='Path to the EDS file')
    parser.add_argument('--firmware_path', type=str, required=True, help='Path to the firmware file')
    args = parser.parse_args()

    # Call fw_upgrade.py with the provided arguments
    cmd = [
        'python3', './tests/fw_update.py',
        '--interface', args.interface,
        '--node_id', str(args.node_id),
        '--firmware_mode', "single",
        '--eds_path', args.eds_path,
        '--firmware_path', args.firmware_path
    ]
   
    try:
        # print("Wrigint firmware Xxx, single")
        # subprocess.run(cmd, check=True)
        # reset_target(args.interface, args.node_id, args.eds_path)
        print("Wrigint firmware Xxx, confirmed")
        cmd = [
            'python3', './tests/fw_update.py',
            '--interface', args.interface,
            '--node_id', str(args.node_id),
            '--firmware_mode', "confirmed",
            '--eds_path', args.eds_path,
            '--firmware_path', args.firmware_path
        ]
        subprocess.run(cmd, check=True)
        reset_target(args.interface, args.node_id, args.eds_path)



    except subprocess.CalledProcessError as e:
        print(f"Firmware upgrade failed: {e}")


if __name__ == '__main__':
    main()