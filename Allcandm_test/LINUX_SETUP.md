# Linux系统使用指南

## 概述

本指南说明如何在Linux系统上配置和使用多设备测试脚本。

## 系统要求

- Linux发行版（Ubuntu, Debian, CentOS等）
- Python 3.8 或更高版本
- CAN接口（原生CAN或USB转CAN适配器）
- root权限（用于配置CAN接口）

## 安装步骤

### 1. 安装系统依赖

```bash
# Ubuntu/Debian
sudo apt-get update
sudo apt-get install -y python3-pip python3-venv can-utils

# CentOS/RHEL
sudo yum install -y python3-pip python3-venv can-utils
```

### 2. 安装Python依赖

```bash
# 方式1：使用虚拟环境（推荐）
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 方式2：系统级安装
pip3 install -r requirements.txt
```

### 3. 配置CAN接口

#### 方式A：使用原生CAN接口（如can0）

```bash
# 配置CAN接口（1Mbps波特率）
sudo ip link set can0 up type can bitrate 1000000

# 检查接口状态
ip link show can0

# 应该看到类似输出：
# 3: can0: <NOARP,UP,LOWER_UP,ECHO> mtu 16 qdisc pfifo_fast state UNKNOWN mode DEFAULT group default qlen 10
```

#### 方式B：使用USB转CAN适配器

```bash
# 加载slcan驱动
sudo modprobe slcan

# 配置USB转CAN适配器（根据实际设备调整）
# 参数说明：
# -o: 打开模式
# -s8: 波特率设置（8 = 1Mbps）
# -t hw: 硬件流控
# -S 115200: 串口波特率
# /dev/ttyUSB0: USB转串口设备（根据实际情况调整）
sudo slcand -o -s8 -t hw -S 115200 /dev/ttyUSB0 can0

# 启动CAN接口
sudo ip link set can0 up

# 检查接口状态
ip link show can0
```

### 4. 配置防火墙（如需要）

如果系统启用了防火墙，需要开放UDP端口：

```bash
# Ubuntu/Debian (ufw)
sudo ufw allow 5000:5003/udp

# CentOS/RHEL (firewalld)
sudo firewall-cmd --add-port=5000-5003/udp --permanent
sudo firewall-cmd --reload
```

## 配置文件设置

### 1. 复制Linux配置示例

```bash
cp devices_config_linux.json.example devices_config.json
```

### 2. 编辑配置文件

编辑 `devices_config.json`，确保 `interface` 字段设置为正确的CAN接口名：

```json
{
  "interface": "can0",  // Linux使用 can0, can1 等
  ...
}
```

## 运行测试

### 1. 确保CAN接口已配置

```bash
# 检查CAN接口状态
ip link show can0

# 如果接口未启动，启动它
sudo ip link set can0 up
```

### 2. 运行测试脚本

```bash
# 确保脚本有执行权限
chmod +x read_multidevice_json.sh

# 运行测试
./read_multidevice_json.sh
```

## 常见问题

### 1. CAN接口连接失败

**错误**: `Error connecting to CAN interface`

**解决方案**:
```bash
# 检查CAN接口是否存在
ip link show can0

# 如果不存在，配置接口
sudo ip link set can0 up type can bitrate 1000000

# 检查接口是否启动
ip link show can0 | grep UP
```

### 2. 权限不足

**错误**: `Permission denied` 或 `Operation not permitted`

**解决方案**:
```bash
# 方式1：使用sudo运行（不推荐，但可以临时使用）
sudo ./read_multidevice_json.sh

# 方式2：将用户添加到dialout组（USB转CAN设备）
sudo usermod -a -G dialout $USER
# 然后重新登录

# 方式3：配置udev规则（推荐，永久解决）
sudo nano /etc/udev/rules.d/99-can.rules
# 添加以下内容（根据实际设备调整）:
# KERNEL=="ttyUSB*", MODE="0666", GROUP="dialout"
# 然后重新加载规则:
sudo udevadm control --reload-rules
```

### 3. CAN接口未找到

**错误**: `Interface can0 not found`

**解决方案**:
```bash
# 检查可用的CAN接口
ip link show | grep can

# 如果使用USB转CAN，检查USB设备
lsusb | grep -i can

# 检查驱动是否加载
lsmod | grep slcan
lsmod | grep can
```

### 4. UDP端口被占用

**错误**: `Address already in use`

**解决方案**:
```bash
# 检查端口占用
sudo netstat -ulnp | grep 5000

# 或者使用ss命令
sudo ss -ulnp | grep 5000

# 终止占用端口的进程（根据实际情况调整PID）
sudo kill -9 <PID>
```

## 性能优化

### 1. 增加CAN接口队列长度

```bash
sudo ip link set can0 txqueuelen 1000
```

### 2. 调整系统参数

```bash
# 增加网络缓冲区大小
sudo sysctl -w net.core.rmem_max=134217728
sudo sysctl -w net.core.wmem_max=134217728
```

## 验证测试

运行以下命令验证CAN接口工作正常：

```bash
# 发送测试CAN消息
candump can0

# 在另一个终端发送测试消息
cansend can0 123#DEADBEEF
```

如果能看到消息，说明CAN接口配置正确。

## 自动启动CAN接口（可选）

创建systemd服务自动配置CAN接口：

```bash
sudo nano /etc/systemd/system/can0.service
```

添加以下内容：

```ini
[Unit]
Description=Configure CAN interface can0
After=network.target

[Service]
Type=oneshot
ExecStart=/sbin/ip link set can0 up type can bitrate 1000000
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
```

启用服务：

```bash
sudo systemctl enable can0.service
sudo systemctl start can0.service
```

## 参考资源

- [Linux CAN文档](https://www.kernel.org/doc/html/latest/networking/can.html)
- [can-utils工具](https://github.com/linux-can/can-utils)
- [SocketCAN文档](https://www.kernel.org/doc/html/latest/networking/can.html)

