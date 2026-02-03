#!/bin/bash
set -e

# =============================
# 基于JSON配置的多设备测试脚本
# =============================

echo "开始多设备测试（JSON配置模式）..."
echo "系统: $(uname -s)"
echo "时间: $(date)"
echo

OS_TYPE=$(uname -s)
CONFIG_FILE="devices_config.json"

# =============================
# 自动检测 Python 解释器
# =============================
PYTHON_CMD=""

# 优先使用 pyenv Python 3.11.9
if [ -f "$HOME/.pyenv/versions/3.11.9/bin/python3" ]; then
    if "$HOME/.pyenv/versions/3.11.9/bin/python3" -c "import canopen" 2>/dev/null; then
        PYTHON_CMD="$HOME/.pyenv/versions/3.11.9/bin/python3"
        echo "使用 pyenv Python 3.11.9"
    fi
fi

# 系统 python3
if [ -z "$PYTHON_CMD" ]; then
    if python3 -c "import canopen" 2>/dev/null; then
        PYTHON_CMD="python3"
        echo "使用系统 python3"
    fi
fi

# python（兜底）
if [ -z "$PYTHON_CMD" ]; then
    if python -c "import canopen" 2>/dev/null; then
        PYTHON_CMD="python"
        echo "使用 python 命令"
    fi
fi

# Linux venv（兜底）
if [ -z "$PYTHON_CMD" ] && [ "$OS_TYPE" = "Linux" ]; then
    if [ -f "./venv/bin/python3" ]; then
        if ./venv/bin/python3 -c "import canopen" 2>/dev/null; then
            PYTHON_CMD="./venv/bin/python3"
            echo "使用虚拟环境 python3"
        fi
    fi
fi

if [ -z "$PYTHON_CMD" ]; then
    echo "❌ 找不到安装了 canopen 的 Python 解释器"
    exit 1
fi

echo "Python解释器: $PYTHON_CMD"
echo

# =============================
# 依赖检查
# =============================
echo "检查依赖模块..."

REQUIRED_MODULES=(
    canopen
    loguru
    numpy
    cv2
    serial
)

MISSING=0

for m in "${REQUIRED_MODULES[@]}"; do
    if $PYTHON_CMD -c "import $m" 2>/dev/null; then
        echo "  ✅ $m"
    else
        echo "  ❌ $m 未安装"
        MISSING=1
    fi
done

if [ "$MISSING" -eq 1 ]; then
    echo
    echo "❌ 缺少依赖，请执行："
    echo "  $PYTHON_CMD -m pip install -r requirements.txt"
    echo "或："
    echo "  $PYTHON_CMD -m pip install canopen loguru numpy opencv-python pyserial"
    exit 1
fi

echo "所有依赖检查通过"
echo

# =============================
# 配置文件检查
# =============================
if [ ! -f "$CONFIG_FILE" ]; then
    echo "❌ 未找到配置文件: $CONFIG_FILE"
    exit 1
fi

echo "使用配置文件: $CONFIG_FILE"
echo

# =============================
# 启动 Python 主程序
# =============================
echo "启动多设备测试脚本..."
echo

#!/bin/bash
set -e

trap 'cleanup' INT TERM

cleanup() {
    echo
    echo "🛑 捕获 Ctrl+C，正在终止 Python 进程..."
    kill -TERM "$PY_PID" 2>/dev/null || true
    wait "$PY_PID" 2>/dev/null || true
    echo "✅ 已退出"
    exit 0
}

# ……前面你的检测代码全部保留……

echo "启动多设备测试脚本..."
echo

$PYTHON_CMD ./continuous_reading_multidevice_json_with_power.py \
    --config "$CONFIG_FILE" \

# $PYTHON_CMD ./continuous_reading_multidevice_json.py \
#     --config "$CONFIG_FILE" \
#     --max-cycle 0 \
#     --cycle-mode \
#     --check-interval 0.5 &
# PY_PID=$!

# wait "$PY_PID"



