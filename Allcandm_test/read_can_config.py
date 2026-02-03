import canopen
import argparse

# ====== 默认配置 ======
DEFAULT_CHANNEL = "can_usb"
DEFAULT_BITRATE = 1000000
DEFAULT_NODE_ID = 1
EDS_FILE = "ALLCAN-DATAMATRIX.eds"

# 0x2111 子索引映射
SUB_INDEX_2111 = {
    "Decode Max time": 0x0A,
    "Gain":            0x0B,
    "FastBarrier":     0x0C,
    "FastStep":        0x0D,
    "DBSCAN Epsilon":  0x0E,
    "DBSCAN Minpoints":0x0F
}

# 0x2113 子索引映射
SUB_INDEX_2113 = {
    "Sub01": 0x01,
    "Sub02": 0x02,
    "Sub03": 0x03,
    "Sub04": 0x04,
    "Sub05": 0x05,
    "Sub06": 0x06,
    "Sub07": 0x07,
}

def read_object_with_sub(node, index, sub_map):
    print(f"\n========== 读取 0x{index:04X} ==========")
    for name, sub in sub_map.items():
        try:
            value = node.sdo[index][sub].raw
            print(f"{name:<10} (0x{index:04X}:{hex(sub)}) = {value}")
        except Exception as e:
            print(f"{name} 读取失败: {e}")

def main():
    parser = argparse.ArgumentParser(description="CAN 参数读取工具")
    parser.add_argument("-c", "--channel", default=DEFAULT_CHANNEL, help="CAN通道 (默认: can_usb)")
    parser.add_argument("-b", "--bitrate", type=int, default=DEFAULT_BITRATE, help="波特率 (默认: 1000000)")
    parser.add_argument("-n", "--node", type=int, default=DEFAULT_NODE_ID, help="节点ID (默认: 1)")

    args = parser.parse_args()

    print("========== 当前参数 ==========")
    print(f"Channel : {args.channel}")
    print(f"Bitrate : {args.bitrate}")
    print(f"Node ID : {args.node}")

    network = canopen.Network()
    network.connect(
        channel=args.channel,
        bustype='socketcan',
        bitrate=args.bitrate
    )

    node = network.add_node(args.node, EDS_FILE)

    # 读取 0x2111
    read_object_with_sub(node, 0x2111, SUB_INDEX_2111)

    # 读取 0x2113
    read_object_with_sub(node, 0x2113, SUB_INDEX_2113)

    # 读取 0x2117
    print("\n========== 读取 0x2117 ==========")
    try:
        trans_type = node.sdo[0x2117].raw
        print(f"Transmission Type (0x2117) = {trans_type}")
    except Exception as e:
        print(f"0x2117 读取失败: {e}")

    network.disconnect()


if __name__ == "__main__":
    main()
