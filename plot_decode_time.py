"""
绘制基于时间的 decode_time 曲线
从 app.log 文件中提取时间戳和 decode_time 数据并进行可视化
"""

import re
from datetime import datetime
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import numpy as np

# 配置中文字体
plt.rcParams["font.sans-serif"] = ["Arial Unicode MS", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False  # 解决负号显示问题


def parse_log_file(log_file):
    """
    解析日志文件，提取时间戳和 decode_time

    Args:
        log_file: 日志文件路径

    Returns:
        timestamps: 时间戳列表
        decode_times: decode_time 值列表
    """
    timestamps = []
    decode_times = []

    # 正则表达式匹配日志行
    # 格式: 2025-11-21 05:13:35.299 | INFO | ... decode_time: 16
    pattern = r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}).*decode_time:\s*(\d+)"

    print("开始解析日志文件...")

    with open(log_file, "r", encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if i % 50000 == 0:
                print(f"已处理 {i} 行...")

            match = re.search(pattern, line)
            if match:
                timestamp_str = match.group(1)
                decode_time = int(match.group(2))

                # 将时间字符串转换为 datetime 对象
                timestamp = datetime.strptime(timestamp_str, "%Y-%m-%d %H:%M:%S.%f")

                timestamps.append(timestamp)
                decode_times.append(decode_time)

    print(f"解析完成！共提取 {len(timestamps)} 条数据")
    return timestamps, decode_times


def plot_decode_time(timestamps, decode_times, output_file="decode_time_plot.png"):
    """
    绘制 decode_time 随时间变化的曲线

    Args:
        timestamps: 时间戳列表
        decode_times: decode_time 值列表
        output_file: 输出图片文件名
    """
    print("开始绘制图表...")

    # 创建图表 - 使用子图布局
    fig, (ax1) = plt.subplots(1, 1, figsize=(16, 10))

    # 子图1: 原始数据曲线
    ax1.plot(timestamps, decode_times, alpha=0.6, linewidth=0.5, color="blue")
    ax1.set_xlabel("Time", fontsize=12)
    ax1.set_ylabel("Decode Time (ms)", fontsize=12)
    ax1.set_title("Decode Time vs Time - Raw Data", fontsize=14, fontweight="bold")
    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M:%S"))
    plt.setp(ax1.xaxis.get_majorticklabels(), rotation=45)
    ax1.grid(True, alpha=0.3, linestyle="--")


    # 计算统计信息
    decode_times_array = np.array(decode_times)
    avg_decode_time = np.mean(decode_times_array)
    max_decode_time = np.max(decode_times_array)
    min_decode_time = np.min(decode_times_array)
    std_decode_time = np.std(decode_times_array)
    median_decode_time = np.median(decode_times_array)

    # 在第一个子图上添加统计信息
    stats_text = f"Statistics:\nMean: {avg_decode_time:.2f} ms\nMedian: {median_decode_time:.2f} ms\nStd Dev: {std_decode_time:.2f} ms\nMax: {max_decode_time} ms\nMin: {min_decode_time} ms\nSamples: {len(decode_times)}"
    ax1.text(
        0.02,
        0.98,
        stats_text,
        transform=ax1.transAxes,
        verticalalignment="top",
        bbox=dict(boxstyle="round", facecolor="wheat", alpha=0.8),
        fontsize=10,
        family="monospace",
    )

    # 添加平均值参考线
    ax1.axhline(
        y=avg_decode_time,
        color="r",
        linestyle="--",
        linewidth=1.5,
        alpha=0.7,
        label=f"Mean: {avg_decode_time:.2f} ms",
    )
    ax1.legend(loc="upper right")

    # 调整布局
    plt.tight_layout()

    # 保存图片
    plt.savefig(output_file, dpi=300, bbox_inches="tight")
    print(f"图表已保存到: {output_file}")

    # 显示图表
    plt.show()

    # 打印统计信息
    print("\n统计信息:")
    print(f"  平均 decode_time: {avg_decode_time:.2f} ms")
    print(f"  中位数 decode_time: {median_decode_time:.2f} ms")
    print(f"  标准差: {std_decode_time:.2f} ms")
    print(f"  最大 decode_time: {max_decode_time} ms")
    print(f"  最小 decode_time: {min_decode_time} ms")
    print(f"  数据点数量: {len(decode_times)}")

    # 分布统计
    percentile_95 = np.percentile(decode_times_array, 95)
    percentile_99 = np.percentile(decode_times_array, 99)
    print(f"\n百分位数:")
    print(f"  95th percentile: {percentile_95:.2f} ms")
    print(f"  99th percentile: {percentile_99:.2f} ms")


def main():
    log_file = "app.log"
    output_file = "decode_time_plot.png"

    # 解析日志文件
    timestamps, decode_times = parse_log_file(log_file)

    if not timestamps:
        print("错误: 未找到任何 decode_time 数据")
        return

    # 绘制图表
    plot_decode_time(timestamps, decode_times, output_file)


if __name__ == "__main__":
    main()
