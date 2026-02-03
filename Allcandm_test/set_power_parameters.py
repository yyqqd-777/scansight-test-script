import serial
import time

def calculate_crc(data):
    """计算CRC校验码"""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc

def set_voltage(port='COM3', baudrate=9600, slave_address=6, voltage=30.0):
    """设置电压值
    Args:
        port: 串口名称
        baudrate: 波特率
        slave_address: 从站地址
        voltage: 设置电压值
    """
    try:
        # 打开串口
        ser = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=1
        )
        
        # 构建数据部分
        data = bytearray([
            0x04,         # 控制字节
            0x00,         # 填充字节
            0x00, 0x00,   # 设置电压
            0x00, 0x00    # 填充
        ])
        
        # 设置电压值（假设精度为0.01V）
        voltage_int = int(voltage * 100)
        # 注意：电压值需要按小端序排列
        data[2:4] = voltage_int.to_bytes(2, byteorder='little')
        
        # 构建完整命令
        command = bytearray([
            slave_address,  # 从站地址
            0x10,          # 功能码：写指令
            0x00, 0x00,    # 起始地址：0x0000
            0x00, 0x03,    # 数据长度：0x0003
            0x06           # 字节计数：0x06
        ])
        
        # 添加数据部分
        command.extend(data)
        
        # 计算CRC校验码
        crc = calculate_crc(command)
        command.extend([crc & 0xFF, (crc >> 8) & 0xFF])
        
        # 发送命令
        print(f"发送电压设置命令: {' '.join([f'{b:02X}' for b in command])}")
        ser.write(command)
        time.sleep(0.1)  # 等待响应
        
        # 读取响应
        response = ser.read(8)  # 预期响应长度：8字节
        print(f"收到响应: {' '.join([f'{b:02X}' for b in response])}")
        
        if len(response) == 8:
            # 验证响应格式
            if (response[0] == slave_address and  # 从站地址
                response[1] == 0x10 and          # 功能码
                response[2] == 0x00 and          # 起始地址高字节
                response[3] == 0x00 and          # 起始地址低字节
                response[4] == 0x00 and          # 数据长度高字节
                response[5] == 0x03):            # 数据长度低字节
                
                # 验证CRC
                received_crc = int.from_bytes(response[6:8], byteorder='little')
                calculated_crc = calculate_crc(response[0:6])
                
                if received_crc == calculated_crc:
                    print("电压设置成功")
                else:
                    print(f"CRC校验失败 (接收: 0x{received_crc:04X}, 计算: 0x{calculated_crc:04X})")
            else:
                print("响应格式错误")
        else:
            print(f"未收到有效响应，收到数据长度: {len(response)}")
            
    except serial.SerialException as e:
        print(f"串口错误: {e}")
    finally:
        if 'ser' in locals() and ser.is_open:
            ser.close()

def set_current(port='COM1', baudrate=4800, slave_address=6, current=1.0):
    """设置电流值
    Args:
        port: 串口名称
        baudrate: 波特率
        slave_address: 从站地址
        current: 设置电流值（单位：A）
    """
    try:
        # 打开串口
        ser = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=1
        )
        
        # 构建数据部分
        data = bytearray([
            0x04,         # 控制字节
            0x00,         # 填充字节
            0x00, 0x00,   # 填充
            0x00, 0x00    # 设置电流
        ])
        
        # 设置电流值（精度为0.01A）
        current_int = int(current * 100)  # 将电流值转换为0.01A的整数值
        data[4:6] = current_int.to_bytes(2, byteorder='little')  # 小端序排列
        
        # 构建完整命令
        command = bytearray([
            slave_address,  # 从站地址
            0x10,          # 功能码：写指令
            0x00, 0x00,    # 起始地址：0x0000
            0x00, 0x03,    # 数据长度：0x0003
            0x06           # 字节计数：0x06
        ])
        
        # 添加数据部分
        command.extend(data)
        
        # 计算CRC校验码
        crc = calculate_crc(command)
        command.extend([crc & 0xFF, (crc >> 8) & 0xFF])
        
        # 发送命令
        print(f"发送电流设置命令: {' '.join([f'{b:02X}' for b in command])}")
        ser.write(command)
        time.sleep(0.1)  # 等待响应
        
        # 读取响应
        response = ser.read(8)  # 预期响应长度：8字节
        print(f"收到响应: {' '.join([f'{b:02X}' for b in response])}")
        
        if len(response) == 8:
            # 验证响应格式
            if (response[0] == slave_address and  # 从站地址
                response[1] == 0x10 and          # 功能码
                response[2] == 0x00 and          # 起始地址高字节
                response[3] == 0x00 and          # 起始地址低字节
                response[4] == 0x00 and          # 数据长度高字节
                response[5] == 0x03):            # 数据长度低字节
                
                # 验证CRC
                received_crc = int.from_bytes(response[6:8], byteorder='little')
                calculated_crc = calculate_crc(response[0:6])
                
                if received_crc == calculated_crc:
                    print("电流设置成功")
                else:
                    print(f"CRC校验失败 (接收: 0x{received_crc:04X}, 计算: 0x{calculated_crc:04X})")
            else:
                print("响应格式错误")
        else:
            print(f"未收到有效响应，收到数据长度: {len(response)}")
            
    except serial.SerialException as e:
        print(f"串口错误: {e}")
    finally:
        if 'ser' in locals() and ser.is_open:
            ser.close()

def set_voltage_current(port='COM1', baudrate=4800, slave_address=6, voltage=30.0, current=1.0, power_on=None):
    """同时设置电压和电流值，并可选择控制电源开关状态
    Args:
        port: 串口名称
        baudrate: 波特率
        slave_address: 从站地址
        voltage: 设置电压值（单位：V）
        current: 设置电流值（单位：A）
        power_on: 控制电源开关状态，True表示打开，False表示关闭，None表示不改变状态
    """
    try:
        # 打开串口
        ser = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=1
        )
        
        # 构建数据部分
        data = bytearray([
            0x04,         # 控制字节
            0x00,         # 填充字节
            0x00, 0x00,   # 设置电压
            0x00, 0x00    # 设置电流
        ])
        
        # 设置电压值（精度为0.01V）
        voltage_int = int(voltage * 100)
        data[2:4] = voltage_int.to_bytes(2, byteorder='little')
        
        # 设置电流值（精度为0.01A）
        current_int = int(current * 100)
        data[4:6] = current_int.to_bytes(2, byteorder='little')
        
        # 设置电源状态位（第7个字节的第0位）
        if power_on is not None:
            if power_on:
                data[0] |= 0x01  # 设置第0位为1，打开电源
            else:
                data[0] &= 0xFE  # 设置第0位为0，关闭电源
        
        # 构建完整命令
        command = bytearray([
            slave_address,  # 从站地址
            0x10,          # 功能码：写指令
            0x00, 0x00,    # 起始地址：0x0000
            0x00, 0x03,    # 数据长度：0x0003
            0x06           # 字节计数：0x06
        ])
        
        # 添加数据部分
        command.extend(data)
        
        # 计算CRC校验码
        crc = calculate_crc(command)
        command.extend([crc & 0xFF, (crc >> 8) & 0xFF])
        
        # 发送命令
        print(f"发送电压电流设置命令: {' '.join([f'{b:02X}' for b in command])}")
        ser.write(command)
        time.sleep(0.1)  # 等待响应
        
        # 读取响应
        response = ser.read(8)  # 预期响应长度：8字节
        print(f"收到响应: {' '.join([f'{b:02X}' for b in response])}")
        
        if len(response) == 8:
            # 验证响应格式
            if (response[0] == slave_address and  # 从站地址
                response[1] == 0x10 and          # 功能码
                response[2] == 0x00 and          # 起始地址高字节
                response[3] == 0x00 and          # 起始地址低字节
                response[4] == 0x00 and          # 数据长度高字节
                response[5] == 0x03):            # 数据长度低字节
                
                # 验证CRC
                received_crc = int.from_bytes(response[6:8], byteorder='little')
                calculated_crc = calculate_crc(response[0:6])
                
                if received_crc == calculated_crc:
                    status_msg = "电压电流设置成功"
                    if power_on is not None:
                        status_msg += f"，电源已{'打开' if power_on else '关闭'}"
                    print(status_msg)
                else:
                    print(f"CRC校验失败 (接收: 0x{received_crc:04X}, 计算: 0x{calculated_crc:04X})")
            else:
                print("响应格式错误")
        else:
            print(f"未收到有效响应，收到数据长度: {len(response)}")
            
    except serial.SerialException as e:
        print(f"串口错误: {e}")
    finally:
        if 'ser' in locals() and ser.is_open:
            ser.close()

if __name__ == "__main__":
    # 同时设置电压和电流：30V，1A
    set_voltage_current(
        port='COM3',        # 串口名称
        baudrate=9600,       # 波特率
        slave_address=1,     # 从站地址
        voltage=30.0,        # 设置电压
        current=1.0          # 设置电流
    ) 