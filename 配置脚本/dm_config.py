import canopen
import argparse
import json
import os

# 中英文配置项映射
CONFIG_MAPPING = {
    "传感器配置": "Sensor configuration",
    "DM码符号尺寸": "Datamatrix type",
    "DM码边长_单位0.1mm": "Datamatrix size mmx10",
    "卷积阈值": "Convolution threshold",
    "曝光时间": "Exposure",
    "垂直距离": "Nominal distance mm",
    "LED亮度": "LED power control",
    "忽略VL53": "Ignore VL53",
    "运行模式": "Operation Mode",
    "多码模式垂直偏移": "Dense Mode Vertical Offset",
    "最大解码时间": "Decode Max time",
    "增益": "Gain",
    "TCPIP": "TCPIP",
    "本机ip": "Source IP",
    "本机端口": "Source TCP Port",
    "目标ip": "Target IP",
    "网络掩码": "Net mask",
    "网关ip": "Gateway IP",
    "解码结果传输方式": "Transmission Type"
}

def translate_config(config_data):
    """将中文配置转换为英文配置"""
    translated = {}

    for key, value in config_data.items():
        # 获取英文键名
        english_key = CONFIG_MAPPING.get(key, key)

        if isinstance(value, dict):
            # 递归处理嵌套字典
            translated[english_key] = {}
            for sub_key, sub_value in value.items():
                english_sub_key = CONFIG_MAPPING.get(sub_key, sub_key)
                translated[english_key][english_sub_key] = sub_value
        else:
            translated[english_key] = value

    return translated

class ValueConverter:
    def __init__(self, key, value):
        self.key = key
        self.value = value

    def is_ip(self, data):
        """检查数据是否为IP地址格式"""
        if isinstance(data, str) == False:
            return False

        parts = data.split('.')
        return len(parts) == 4 and all(part.isdigit() and 0 <= int(part) <= 255 for part in parts)

    def to_raw(self):

        if self.is_ip(self.value):
            return bytes(int(part) for part in reversed(self.value.split('.')))
        else:
            return self.value



parser = argparse.ArgumentParser(description='CANopen 配置工具')
parser.add_argument('--nodeid', type=int, required=True, help='CANopen 节点ID')
parser.add_argument('--eds', type=str, required=True, help='EDS 文件路径')
parser.add_argument('--config', type=str, default=os.path.join(os.path.dirname(__file__), 'config.json'), help='配置文件路径')
args = parser.parse_args()

# 读取配置文件
with open(args.config, 'r', encoding='utf-8') as f:
    config = json.load(f)

# 如果配置文件包含中文键,则进行转换
if any(key in CONFIG_MAPPING for key in config.keys()):
    print("检测到中文配置文件,正在转换为英文格式...")
    config = translate_config(config)
    print("配置转换完成")


# 创建 CANopen 网络对象
network = canopen.Network()
network.connect(bustype='socketcan', channel='can0', bitrate=1000000)

# 添加一个节点，使用命令行参数
node = canopen.RemoteNode(args.nodeid, args.eds)
network.add_node(node)


# 读取对象字典中的设备类型（Index: 0x1000, Subindex: 0）
device_type = node.sdo[0x1000].raw
print(f"Device type: {device_type}")

# 根据 config.json 写入 SDO 对象
for index_key, index_value in config.items():
    if isinstance(index_value, dict):
        # 有 subindex
        for subindex_key, subindex_value in index_value.items():
            try:
                print(f"写入 Index: {index_key}, Subindex: {subindex_key} = {subindex_value}")
                node.sdo[index_key][subindex_key].raw = ValueConverter(subindex_key, subindex_value).to_raw()
            except Exception as e:
                print(f"警告: 写入 Index: {index_key}, Subindex: {subindex_key} 失败: {e}")
    else:
        # 无 subindex
        try:
            print(f"写入 Index: {index_key} = {index_value}")
            node.sdo[index_key].raw = ValueConverter(index_key, index_value).to_raw()
        except Exception as e:
            print(f"警告: 写入 Index: {index_key} 失败: {e}")

# 保存配置到设备
node.sdo[0x1010][0x01].raw = 0x65766173

network.disconnect()
