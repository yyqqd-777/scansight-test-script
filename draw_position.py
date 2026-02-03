import re
import matplotlib.pyplot as plt
import matplotlib

# 中文显示支持
matplotlib.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'Microsoft YaHei']
matplotlib.rcParams['axes.unicode_minus'] = False

# 日志文件路径
log_file_path = "test.log"

# 正则表达式
rate_pattern = re.compile(r"扫码次数 (\d+) / 扫码成功次数: (\d+) / 扫码成功率：([\d\.]+)%")
status_pattern = re.compile(
    r"Status: (\d+) Label: (.+?) distance: ([\d\-\.]+) mm  px: ([\d\-\.]+) , py: ([\d\-\.]+) , px_mm: ([\d\-\.]+) , py_mm: ([\d\-\.]+) , angle: ([\d\-\.]+)"
)

# 数据存储
data_buffers = {
    "scan_rate": ([], []),
    "angle": ([], []),
    "px_mm": ([], []),
    "py_mm": ([], []),
}

# 读取并解析日志文件中的所有数据
with open(log_file_path, "r", encoding="utf-8") as f:
    idx = 0
    for line in f:
        
        rate_match = rate_pattern.search(line)
        if rate_match:
            val = float(rate_match.group(3))
            x, y = data_buffers["scan_rate"]
            x.append(idx)
            y.append(val)

        status_match = status_pattern.search(line)
        if status_match:
            angle = float(status_match.group(8))
            px_mm = float(status_match.group(6))
            py_mm = float(status_match.group(7))
            for key, val in zip(["angle", "px_mm", "py_mm"], [angle, px_mm, py_mm]):
                x, y = data_buffers[key]
                x.append(idx)
                y.append(val)
            idx += 1

# 创建静态图表
fig, axs = plt.subplots(4, 1, figsize=(10, 12))

plot_config = {
    "scan_rate": (axs[0], "扫码成功率(%)", "tab:green"),
    "angle":     (axs[1], "angle", "tab:red"),
    "px_mm":     (axs[2], "px_mm", "tab:blue"),
    "py_mm":     (axs[3], "py_mm", "tab:orange"),
}

# 绘制所有数据
for key, (ax, ylabel, color) in plot_config.items():
    x, y = data_buffers[key]
    if x and y:  # 只有在有数据时才绘制
        ax.plot(x, y, color=color, label=key)
        ax.set_ylabel(ylabel)
        ax.legend()
        ax.grid(True)

plt.tight_layout()
plt.show()
