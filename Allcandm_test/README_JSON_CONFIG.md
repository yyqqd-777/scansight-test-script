# 多设备测试JSON配置模式说明

## 概述

本次改动将多设备测试从命令行参数模式改为JSON配置文件模式，使配置更清晰、易于管理。

**支持平台**: macOS 和 Linux

## 新增文件

### 1. `devices_config.json`
JSON配置文件，包含所有设备的配置信息：
- 全局配置：CAN接口、EDS文件路径
- 设备配置：每个设备的节点ID、IP地址、UDP端口、传感器参数等

### 2. `continuous_reading_multidevice_json.py`
基于JSON配置的多设备测试脚本，主要功能：
- 从JSON文件加载配置
- 支持同时测试多个设备（节点1, 2, 6, 9）
- 每个设备独立处理CAN和UDP数据
- 时间戳比对分析（CAN vs UDP）
- 独立的日志文件（每个设备一个）

### 3. `read_multidevice_json.sh`
运行JSON配置测试的shell脚本

## 配置文件格式

```json
{
  "interface": "/dev/cu.usbmodem112101",  // CAN接口 (macOS: /dev/cu.usbmodem*, Linux: can0/can1)
  "eds_filename": "ALLCAN-DATAMATRIX.eds", // EDS文件路径
  "devices": [
    {
      "node_id": 1,                        // CAN节点ID
      "target_ip": "10.0.64.151",         // 目标IP地址
      "target_udp_port": 5000,            // 目标UDP端口（设备发送端口）
      "udp_listen_port": 5000,             // UDP监听端口（本机接收端口）
      "threshold": 2350,                   // 卷积阈值
      "dm_size_mm": 230,                   // 数据矩阵尺寸（mm）
      "dm_size": 12,                       // 数据矩阵单元数
      "nominal_distance": 70,             // 标称距离（mm）
      "broadcast": 1,                      // 图像广播
      "ignore_vl53": 1,                    // 忽略VL53传感器
      "operation_mode": 3,                 // 操作模式
      "datamatrix_dense_offset": -10,     // 密集模式垂直偏移
      "led": 5,                            // LED功率
      "exposure": 250,                     // 曝光时间（微秒）
      "decode_max_time_ms": 10000,        // 最大解码时间（ms）
      "gain": 10,                          // 增益
      "trans_type": 3                      // 传输类型（3=UDP）
    }
    // ... 更多设备配置
  ]
}
```

## 设备对应关系

根据您的要求，4个设备的对应关系：

| CAN节点ID | IP地址 | UDP端口 | 说明 |
|----------|--------|---------|------|
| 1 | 10.0.64.151 | 5000 | 设备1 |
| 2 | 10.0.64.152 | 5001 | 设备2 |
| 6 | 10.0.64.153 | 5002 | 设备6 |
| 9 | 10.0.64.154 | 5003 | 设备9 |

## 使用方法

### 1. 编辑配置文件
编辑 `devices_config.json`，根据实际需求修改设备参数。

**重要**: 根据操作系统设置正确的CAN接口：
- **macOS**: 使用 `/dev/cu.usbmodem112101` 或类似的USB转CAN设备路径
- **Linux**: 使用 `can0`, `can1` 等原生CAN接口名

### 2. Linux系统CAN接口配置（仅Linux需要）

在Linux系统上，需要先配置CAN接口：

```bash
# 配置CAN接口（以can0为例）
sudo ip link set can0 up type can bitrate 1000000

# 检查CAN接口状态
ip link show can0

# 如果使用USB转CAN适配器，可能需要加载slcan驱动
# sudo modprobe slcan
# sudo slcand -o -s8 -t hw -S 115200 /dev/ttyUSB0 can0
```

### 3. 运行测试
```bash
# 方式1：使用shell脚本（推荐）
chmod +x read_multidevice_json.sh
./read_multidevice_json.sh

# 方式2：直接运行Python脚本
python3 continuous_reading_multidevice_json.py --config devices_config.json
```

## 主要功能特性

### 1. 并行测试
- **所有设备同时启动**：使用线程池并行启动所有设备
- 每个设备独立运行：独立的网络连接、UDP线程、日志文件
- 共享CAN接口：所有设备通过同一个CAN接口通信（CAN总线支持多设备）

### 2. CAN数据接收
- 通过CANopen TPDO接收设备数据
- 记录捕获时间戳和解码完成时间戳
- 统计扫码次数、成功率、解码时间等

### 2. UDP数据接收
- 每个设备独立UDP监听线程
- 解析UDP数据包（支持分号和逗号分隔）
- 提取解码完成时间戳

### 3. 时间戳比对
- 实时比对CAN和UDP时间戳
- 统计UDP缺失和CAN缺失的数量
- 在日志中输出比对结果

### 4. 独立日志
- 每个设备生成独立的日志文件
- 格式：`dm_test_node_{node_id}_{timestamp}.log`
- 同时输出到控制台（带颜色标记）

### 5. 数据处理
- 保持原有的数据处理方法
- 统计扫码成功率、超时率
- 计算平均/最大/最小解码时间

## 改动说明

### 相比原版本的改进

1. **并行测试**
   - **所有设备同时启动**：使用ThreadPoolExecutor并行启动
   - 提高测试效率：4个设备同时运行，无需等待
   - CAN总线支持：原生支持多设备同时访问

2. **配置管理**
   - 从命令行参数改为JSON配置文件
   - 更清晰的配置结构
   - 易于版本控制和修改

3. **设备独立性**
   - 每个设备独立的时间戳集合
   - 独立的线程锁，避免数据竞争
   - 独立的日志文件
   - 独立的网络连接和UDP线程

4. **UDP处理**
   - 集成UDP数据解析功能
   - 时间戳比对分析
   - 支持多设备同时接收UDP数据

5. **错误处理**
   - 更完善的异常处理
   - 详细的错误日志
   - 资源清理机制

## 注意事项

1. **操作系统差异**
   - **macOS**: 使用 `slcan` 类型，接口路径如 `/dev/cu.usbmodem112101`
   - **Linux**: 使用 `socketcan` 类型，接口名如 `can0`, `can1`
   - 脚本会自动检测操作系统并选择正确的总线类型

2. **并行测试模式**
   - **所有设备同时启动**：使用线程池并行启动所有4个设备
   - 每个设备有独立的网络连接和UDP线程
   - CAN总线支持多设备同时访问，无需延迟
   - 所有设备共享同一个CAN接口（通过canable连接）

3. **CAN总线配置**
   - **macOS**: USB转CAN适配器通常自动识别，无需额外配置
   - **Linux**: 需要手动配置CAN接口（见上面的配置步骤）
   - 所有设备通过同一个CAN接口通信（CAN总线原生支持多设备）

3. **UDP端口**
   - 确保每个设备的UDP监听端口不冲突
   - 建议使用5000-5003端口范围

4. **网络配置**
   - 确保设备IP地址在10.0.64.x网段
   - 确保交换机连接正常

5. **日志文件**
   - 日志文件会自动轮转（单文件最大10GB）
   - 保留100天的日志
   - 自动压缩为zip格式

6. **权限问题（Linux）**
   - 配置CAN接口需要root权限（sudo）
   - 运行脚本通常不需要root权限（如果CAN接口已配置好）
   - 如果遇到权限问题，可能需要将用户添加到相应的用户组

## 故障排查

1. **设备连接失败**
   - **macOS**: 检查USB转CAN适配器是否连接，接口路径是否正确
   - **Linux**: 检查CAN接口是否已配置并启动（`ip link show can0`）
   - 检查节点ID是否匹配
   - 检查EDS文件路径
   - 查看日志中的详细错误信息

2. **CAN接口连接失败（Linux）**
   - 确认CAN接口已配置: `ip link show can0`
   - 确认CAN接口已启动: `ip link set can0 up`
   - 检查接口类型和波特率是否正确
   - 如果使用USB转CAN，检查驱动是否加载: `lsmod | grep slcan`

3. **UDP数据接收不到**
   - 检查UDP端口是否被占用: `netstat -ulnp | grep 5000`
   - 检查网络连接
   - 检查设备trans_type配置（应为3）
   - 检查防火墙设置（Linux可能需要开放UDP端口）

4. **时间戳比对异常**
   - 检查CAN和UDP数据是否正常接收
   - 查看日志中的时间戳统计信息

5. **Python环境问题**
   - 确保已安装所有依赖: `pip install -r requirements.txt`
   - Linux上可能需要使用虚拟环境或系统Python
   - 检查Python版本兼容性（推荐Python 3.8+）

## Linux系统快速开始

### 1. 配置CAN接口
```bash
sudo ip link set can0 up type can bitrate 1000000
```

### 2. 复制Linux配置示例
```bash
cp devices_config_linux.json.example devices_config.json
# 编辑 devices_config.json，确保 interface 设置为 "can0"
```

### 3. 运行测试
```bash
./read_multidevice_json.sh
```

详细说明请参考 [LINUX_SETUP.md](LINUX_SETUP.md)

## 后续优化建议

1. 支持并发启动设备（需要CAN总线支持）
2. 添加Web界面实时监控
3. 支持配置文件热重载
4. 添加数据导出功能（CSV/Excel）

