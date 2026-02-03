# Linux系统适配总结

## 完成的适配工作

已成功将多设备测试脚本适配到Linux系统，支持macOS和Linux双平台运行。

## 主要改动

### 1. Python脚本适配 (`continuous_reading_multidevice_json.py`)

#### 新增功能
- **操作系统检测**: 使用 `platform.system()` 自动检测操作系统
- **CAN总线类型自动检测**: `detect_can_bustype()` 函数根据操作系统和接口名称自动选择正确的总线类型
  - macOS: 使用 `slcan` 类型（USB转CAN适配器）
  - Linux: 使用 `socketcan` 类型（原生CAN接口）

#### 代码改动
```python
# 新增导入
import os
import platform

# 新增函数
def detect_can_bustype(interface):
    """根据接口名称和操作系统自动检测CAN总线类型"""
    # 自动检测逻辑...

# 修改连接代码
bustype = detect_can_bustype(interface)
network.connect(channel=interface, bustype=bustype)
```

### 2. Shell脚本适配 (`read_multidevice_json.sh`)

#### 新增功能
- **操作系统检测**: 使用 `uname -s` 检测操作系统类型
- **Linux虚拟环境支持**: 自动检测并使用 `./venv/bin/python3`
- **Linux系统提示**: 在运行前显示CAN接口配置提示

#### 代码改动
```bash
# 检测操作系统
OS_TYPE=$(uname -s)

# Linux虚拟环境检测
if [ -z "$PYTHON_CMD" ] && [ "$OS_TYPE" = "Linux" ]; then
    if [ -f "./venv/bin/python3" ]; then
        # 使用虚拟环境
    fi
fi

# Linux系统提示
if [ "$OS_TYPE" = "Linux" ]; then
    echo "Linux系统提示: CAN接口配置..."
fi
```

### 3. 配置文件适配

#### 新增文件
- `devices_config_linux.json.example`: Linux系统配置示例文件

#### 修改文件
- `devices_config.json`: 添加注释说明Linux和macOS的接口差异

### 4. 文档更新

#### 新增文档
- `LINUX_SETUP.md`: Linux系统详细使用指南
  - 安装步骤
  - CAN接口配置
  - 常见问题排查
  - 性能优化建议

#### 更新文档
- `README_JSON_CONFIG.md`: 添加Linux使用说明和注意事项

## 平台差异说明

### CAN接口配置

| 平台 | 接口格式 | 总线类型 | 示例 |
|------|---------|---------|------|
| macOS | `/dev/cu.usbmodem*` | `slcan` | `/dev/cu.usbmodem112101` |
| Linux | `can0`, `can1` | `socketcan` | `can0` |

### 自动检测逻辑

1. **Linux系统**:
   - 如果接口名是 `can0`, `can1` 等 → 使用 `socketcan`
   - 如果是 `/dev/` 路径 → 使用 `slcan`（USB转CAN）
   - 默认使用 `socketcan`

2. **macOS系统**:
   - 如果是 `/dev/` 路径 → 使用 `slcan`
   - 默认使用 `slcan`

## 使用方法

### macOS系统
```bash
# 配置文件使用
{
  "interface": "/dev/cu.usbmodem112101"
}

# 直接运行
./read_multidevice_json.sh
```

### Linux系统
```bash
# 1. 配置CAN接口
sudo ip link set can0 up type can bitrate 1000000

# 2. 复制Linux配置示例
cp devices_config_linux.json.example devices_config.json

# 3. 编辑配置文件，确保 interface 为 "can0"

# 4. 运行测试
./read_multidevice_json.sh
```

## 测试验证

### Linux系统验证步骤

1. **检查CAN接口**:
   ```bash
   ip link show can0
   ```

2. **测试CAN通信**:
   ```bash
   candump can0
   ```

3. **运行脚本**:
   ```bash
   ./read_multidevice_json.sh
   ```

## 兼容性说明

- ✅ 完全向后兼容macOS系统
- ✅ 自动检测操作系统，无需手动配置
- ✅ 支持Linux原生CAN接口和USB转CAN适配器
- ✅ 配置文件格式统一，只需修改 `interface` 字段

## 注意事项

1. **Linux系统需要root权限配置CAN接口**（但运行脚本通常不需要）
2. **确保CAN接口已正确配置并启动**
3. **防火墙可能需要开放UDP端口**（5000-5003）
4. **USB转CAN适配器可能需要加载驱动**（slcan）

## 故障排查

如果遇到问题，请参考：
- `LINUX_SETUP.md` - Linux详细使用指南
- `README_JSON_CONFIG.md` - 通用使用说明和故障排查

