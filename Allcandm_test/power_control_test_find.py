import time
import sys
import signal
from set_power_parameters import set_voltage_current
import glob

# 自动查找 UT-8890 串口 (ttyXRUSB*)
def find_ut8890_port():
    ports = glob.glob('/dev/ttyXRUSB*')
    if ports:
        return ports[0]  # 取第一个找到的设备
    return None

# 电源控制参数配置
POWER_CONFIG = {
    'port': find_ut8890_port(),
    'baudrate': 9600,       # 波特率
    'slave_address': 1,     # 从站地址
    'initial_voltage': 0.0,  # 初始电压
    'initial_current': 5.0,   # 初始电流
    'max_voltage': 25.0,      # 最大电压
    'voltage_step': 25.0,      # 电压步进值
    'test_duration': 3,      # 测试持续时间（秒）
}

if not POWER_CONFIG['port']:
    print("未找到 UT-8890 串口，请检查设备连接或权限")
    sys.exit(1)

def power_output_on(voltage: float, current: float):
    """开启电源输出"""
    set_voltage_current(
        port=POWER_CONFIG['port'],
        baudrate=POWER_CONFIG['baudrate'],
        slave_address=POWER_CONFIG['slave_address'],
        voltage=voltage,
        current=current,
        power_on=True
    )
    print(f"[POWER ON] V={voltage}V I={current}A")

def power_output_off():
    """关闭电源输出"""
    set_voltage_current(
        port=POWER_CONFIG['port'],
        baudrate=POWER_CONFIG['baudrate'],
        slave_address=POWER_CONFIG['slave_address'],
        voltage=0.0,
        current=0.0,
        power_on=False
    )
    print("[POWER OFF] 输出已关闭")

def power_step_voltage_mode():
    """步进电压测试模式"""
    signal.signal(signal.SIGINT, safe_exit)
    signal.signal(signal.SIGTERM, safe_exit)

    voltage = POWER_CONFIG['initial_voltage']
    current = POWER_CONFIG['initial_current']

    try:
        # 上电
        power_output_on(voltage, current)
        time.sleep(1)

        while voltage <= POWER_CONFIG['max_voltage']:
            print(f"\n[STEP MODE] 当前电压: {voltage}V")

            power_output_on(voltage, current)

            print(f"保持 {POWER_CONFIG['test_duration']} 秒")
            time.sleep(POWER_CONFIG['test_duration'])

            voltage += POWER_CONFIG['voltage_step']

        print("[STEP MODE] 测试完成")

    finally:
        power_output_off()

def safe_exit(signum, frame):
    print("\n检测到中断信号，正在安全关闭电源...")
    power_output_off()
    sys.exit(0)

if __name__ == "__main__":
    print("开始电源步进电压测试...")
    while True:
        power_step_voltage_mode()
