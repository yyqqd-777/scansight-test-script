# 依赖安装指南

## 问题说明

如果运行脚本时出现 `ModuleNotFoundError`，说明缺少必要的 Python 依赖模块。

## 解决方案

### 方法1：使用 requirements.txt（推荐）

```bash
# 使用 pyenv Python 3.11.9（推荐）
~/.pyenv/versions/3.11.9/bin/python3 -m pip install -r requirements.txt

# 或者如果已激活 pyenv 环境
python -m pip install -r requirements.txt
```

### 方法2：手动安装

```bash
# 使用 pyenv Python 3.11.9
~/.pyenv/versions/3.11.9/bin/python3 -m pip install canopen loguru numpy opencv-python

# 或者如果已激活 pyenv 环境
python -m pip install canopen loguru numpy opencv-python
```

## 依赖列表

- `canopen` - CANopen 协议支持
- `loguru` - 日志库
- `numpy` - 数值计算库
- `opencv-python` - 图像处理库（cv2）

## 验证安装

运行以下命令验证所有依赖是否已安装：

```bash
~/.pyenv/versions/3.11.9/bin/python3 -c "import canopen, loguru, numpy, cv2; print('所有依赖已安装')"
```

## 注意事项

1. **Python 环境**: 确保在正确的 Python 环境中安装依赖（pyenv 3.11.9）
2. **权限问题**: 如果遇到权限问题，不要使用 `sudo`，而是使用虚拟环境或用户安装
3. **网络问题**: 如果下载慢，可以使用国内镜像：
   ```bash
   pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
   ```

