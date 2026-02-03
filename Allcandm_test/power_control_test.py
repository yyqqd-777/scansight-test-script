import time
import sys
import signal
from set_power_parameters import set_voltage_current
import serial

# 电源控制参数配置
POWER_CONFIG = {
    'port': 'COM3',        # 串口名称
    # 'port': '/dev/cu.usbmodemQ29465505611',
    'baudrate': 9600,       # 波特率
    'slave_address': 1,     # 从站地址
    'initial_voltage': 0.0,  # 初始电压
    'initial_current': 5.0,   # 初始电流
    'max_voltage': 25.0,      # 最大电压
    'voltage_step': 25.0,      # 电压步进值
    'test_duration': 3,      # 测试持续时间（秒）
}

def power_output_on(voltage: float, current: float):
    """
    开启电源输出，并设置电压/电流
    对应协议：写寄存器 + 电源工作状态 bit = 1
    """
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
    """
    关闭电源输出（强制 0V / 0A）
    对应协议：写寄存器 + 电源工作状态 bit = 0
    """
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
    """
    步进电压测试模式
    - 从 initial_voltage 开始
    - 每次递增 voltage_step
    - 直到 max_voltage
    """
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
    loop_count = 5000      # 循环次数
    on_time = 60         # 上电保持时间（秒）
    off_time = 5         # 断电间隔时间（秒）

    for i in range(loop_count):
        print(f"\n====== 第 {i+1}/{loop_count} 次循环 ======")

        print("上电...")
        power_output_on(24, 1)

        for t in range(on_time, 0, -1):
            print(f"上电剩余 {t}s", end="\r")
            time.sleep(1)

        print("\n断电...")
        power_output_off()

        for t in range(off_time, 0, -1):
            print(f"断电等待 {t}s", end="\r")
            time.sleep(1)

    # ⭐ 循环结束后保持上电
    print("\n循环完成，最终保持上电状态")
    power_output_on(24, 1)

    print("测试结束")
    # while True:
        # power_step_voltage_mode()
        
        # power_output_off()
        # power_output_on(25,3)