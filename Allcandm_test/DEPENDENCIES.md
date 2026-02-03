# Allcandm_test 目录依赖关系分析

本文档列出了 `Allcandm_test/` 目录中使用的、来自项目根目录 `/Users/yyq/Documents/VScode_project/python/scansight-test-script/` 的所有文件和模块。

## 一、Python 模块依赖

### 1. `cia402/` 目录（完整模块）

**位置**: `/Users/yyq/Documents/VScode_project/python/scansight-test-script/cia402/`

**被引用位置**: `Allcandm_test/shared_test.py` 第 34-35 行
```python
sys.path.append("..")
from cia402 import FlowServo
```

**包含的文件**:
- `__init__.py` - 模块初始化文件，导出主要类
- `cia402.py` - CiA 402 标准伺服驱动器基类
- `flowservo.py` - FlowServo 类（继承自 Cia402Servo）
- `leadshine.py` - LeadshineServo 类
- `trajectory.py` - Trajectory 类
- `twain_sync_flowservo.py` - TwainSyncFlowServo 类
- `flowservo.eds` - FlowServo 设备的 EDS 文件（设备描述文件）
- `ISV2-CAN系列设备描述文件.eds` - ISV2-CAN 系列设备的 EDS 文件

**使用场景**:
- `shared_test.py` 中的 `init_frame_servo()` 方法使用 `FlowServo` 类来控制导轨伺服电机
- 路径引用：`"./cia402/flowservo.eds"`（相对路径，从项目根目录）

## 二、EDS 文件依赖

### 1. `ALLCAN-DATAMATRIX.eds`

**位置**: `/Users/yyq/Documents/VScode_project/python/scansight-test-script/ALLCAN-DATAMATRIX.eds`

**被引用位置**: 
- `Allcandm_test/devices_config.json` 中默认配置为 `"ALLCAN-DATAMATRIX.eds"`
- 多个测试脚本中通过配置文件或命令行参数指定

**说明**: 
- `Allcandm_test/` 目录中也有一个副本 `Allcandm_test/ALLCAN-DATAMATRIX.eds`
- 如果使用相对路径从项目根目录运行，会引用根目录的文件
- 如果使用绝对路径或从 `Allcandm_test/` 目录运行，会使用目录内的副本

## 三、依赖关系图

```
项目根目录 (/Users/yyq/Documents/VScode_project/python/scansight-test-script/)
│
├── cia402/                          ← 被 Allcandm_test/shared_test.py 导入
│   ├── __init__.py
│   ├── cia402.py
│   ├── flowservo.py                 ← FlowServo 类
│   ├── leadshine.py
│   ├── trajectory.py
│   ├── twain_sync_flowservo.py
│   ├── flowservo.eds                ← 被 shared_test.py 引用
│   └── ISV2-CAN系列设备描述文件.eds
│
└── ALLCAN-DATAMATRIX.eds            ← 被配置文件引用（可选，目录内有副本）

Allcandm_test/
├── shared_test.py                   ← 导入 cia402.FlowServo
│   └── init_frame_servo()           ← 使用 FlowServo 和 flowservo.eds
│
├── continuous_reading_multidevice_json_power_cycle.py
├── continuous_reading_multidevice_json_test_v01.py
├── continuous_reading_multidevice_json_with_power.py
├── continuous_reading_multidevice_json.py
└── ... (其他测试脚本)
    └── 都导入 shared_test.AllcanDm
```

## 四、重建新项目所需文件清单

如果要重建一个新项目，需要从项目根目录复制以下文件：

### 必需文件：

1. **整个 `cia402/` 目录**（包括所有子文件和子目录）
   ```
   cia402/
   ├── __init__.py
   ├── cia402.py
   ├── flowservo.py
   ├── leadshine.py
   ├── trajectory.py
   ├── twain_sync_flowservo.py
   ├── flowservo.eds
   └── ISV2-CAN系列设备描述文件.eds
   ```

### 可选文件：

2. **`ALLCAN-DATAMATRIX.eds`**（如果不在 `Allcandm_test/` 目录中已有副本）
   - 注意：`Allcandm_test/` 目录中已有副本，但如果需要统一管理，可以复制根目录的版本

## 五、代码修改建议

如果要让 `Allcandm_test/` 目录完全独立，需要修改以下内容：

### 1. 修改 `shared_test.py` 中的导入路径

**当前代码**（第 33-35 行）:
```python
# 添加父目录到路径，以便导入 cia402 模块
sys.path.append("..")
from cia402 import FlowServo
```

**修改方案**:
- 方案 A：将 `cia402/` 目录复制到 `Allcandm_test/` 目录中，然后修改为：
  ```python
  from cia402 import FlowServo
  ```

- 方案 B：保持当前结构，但使用绝对路径或更明确的相对路径

### 2. 修改 `flowservo.eds` 路径引用

**当前代码**（第 302 行）:
```python
self.frame_servo = FlowServo(
    network, SYNC_TIME, servo_config, eds="./cia402/flowservo.eds"
)
```

**修改方案**:
- 如果 `cia402/` 目录在 `Allcandm_test/` 中，路径改为 `"./cia402/flowservo.eds"`（保持不变）
- 如果使用绝对路径，需要根据实际位置调整

## 六、第三方库依赖

以下第三方库需要在 `requirements.txt` 中列出（已在 `Allcandm_test/requirements.txt` 中）：
- `canopen`
- `loguru`
- `numpy`
- `opencv-python` (cv2)
- `pyserial` (serial)
- 其他标准库（time, threading, socket, json, argparse 等）

## 七、总结

**核心依赖**：
1. ✅ `cia402/` 目录（完整模块）- **必需**
2. ⚠️ `ALLCAN-DATAMATRIX.eds` - **可选**（目录内已有副本）

**依赖关系**：
- `shared_test.py` → `cia402.FlowServo`
- `shared_test.py` → `cia402/flowservo.eds`
- 所有测试脚本 → `shared_test.AllcanDm`

**重建新项目步骤**：
1. 复制整个 `Allcandm_test/` 目录
2. 复制整个 `cia402/` 目录到新项目根目录
3. 确保 `shared_test.py` 中的导入路径正确
4. 安装 `requirements.txt` 中的依赖
