#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分析decode结果文件
- 统计成功率(Readed vs NoRead)
- 计算各个时间指标的平均值和最大值
- 计算每个文件总时间的平均值和最大值
- 生成正态分布分析和可视化
"""

import os
import re
import glob
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path
from typing import Dict, List, Tuple
from scipy import stats


def parse_decode_file(filepath: str) -> Tuple[bool, Dict[str, float]]:
    """
    解析单个decode文件

    Args:
        filepath: 文件路径

    Returns:
        (是否成功, 时间数据字典)
    """
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()

        # 检查是否成功读取 - 兼容两种格式
        # 格式1: "Readed" 开头
        # 格式2: "Decode Success" 在 TIME_INFO 中
        success = content.strip().startswith("Readed") or "Decode Success" in content

        # 提取时间数据
        times = {}
        patterns = {
            "corner_detect": r"corner detect time:\s*(\d+)\s*us",
            "nms": r"NMS time:\s*(\d+)\s*us",
            "dbscan": r"DBSCAN time:\s*(\d+)\s*us",
            "decode": r"decode time:\s*(\d+)\s*us",
        }

        for key, pattern in patterns.items():
            match = re.search(pattern, content)
            if match:
                times[key] = float(match.group(1))
            else:
                times[key] = 0.0

        return success, times

    except Exception as e:
        print(f"Error parsing {filepath}: {e}")
        return False, {}


def calculate_normal_distribution_stats(data: List[float]) -> Dict[str, float]:
    """
    计算正态分布统计参数

    Args:
        data: 时间数据列表

    Returns:
        包含均值、标准差、方差等统计参数的字典
    """
    if not data:
        return {}

    data_array = np.array(data)
    mean = np.mean(data_array)
    std = np.std(data_array, ddof=1)  # 使用样本标准差
    variance = np.var(data_array, ddof=1)
    median = np.median(data_array)

    # 进行正态性检验 (Shapiro-Wilk test)
    if len(data) >= 3:
        shapiro_stat, shapiro_p = stats.shapiro(data_array)
    else:
        shapiro_stat, shapiro_p = 0, 0

    return {
        "mean": mean,
        "std": std,
        "variance": variance,
        "median": median,
        "shapiro_stat": shapiro_stat,
        "shapiro_p": shapiro_p,
    }


def plot_normal_distribution(
    all_times: Dict[str, List[float]], total_times: List[float], folder_name: str
) -> None:
    """
    绘制正态分布图

    Args:
        all_times: 各项时间数据字典
        total_times: 总时间列表
        folder_name: 文件夹名称,用于保存图片
    """
    # 设置中文字体
    plt.rcParams["font.sans-serif"] = ["Arial Unicode MS", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    time_labels = {
        "corner_detect": "Corner Detect",
        "nms": "NMS",
        "dbscan": "DBSCAN",
        "decode": "Decode",
        "total": "Total Time",
    }

    # 准备数据
    plot_data = dict(all_times)
    plot_data["total"] = total_times

    # 创建子图
    fig, axes = plt.subplots(3, 2, figsize=(15, 12))
    fig.suptitle(f"时间分布分析 - {folder_name}", fontsize=16, fontweight="bold")

    axes = axes.flatten()

    for idx, (key, label) in enumerate(time_labels.items()):
        if key not in plot_data or not plot_data[key]:
            continue

        ax = axes[idx]
        data = np.array(plot_data[key])

        # 计算统计参数
        mean = np.mean(data)
        std = np.std(data, ddof=1)

        # 绘制直方图
        n, bins, patches = ax.hist(
            data,
            bins=30,
            density=True,
            alpha=0.7,
            color="skyblue",
            edgecolor="black",
            label="实际数据",
        )

        # 绘制正态分布曲线
        x = np.linspace(data.min(), data.max(), 1000)
        normal_curve = stats.norm.pdf(x, mean, std)
        ax.plot(x, normal_curve, "r-", linewidth=2, label="正态分布曲线")

        # 添加均值线
        ax.axvline(
            mean,
            color="green",
            linestyle="--",
            linewidth=2,
            label=f"均值: {mean:.2f} us",
        )

        # 添加±1σ, ±2σ, ±3σ范围
        ax.axvline(
            mean + std,
            color="orange",
            linestyle=":",
            linewidth=1.5,
            alpha=0.7,
            label=f"±1σ",
        )
        ax.axvline(mean - std, color="orange", linestyle=":", linewidth=1.5, alpha=0.7)

        # 设置标题和标签
        ax.set_title(f"{label} Time Distribution", fontweight="bold")
        ax.set_xlabel("Time (us)")
        ax.set_ylabel("Probability Density")
        ax.legend(fontsize=8)
        ax.grid(True, alpha=0.3)

        # 添加统计信息文本框
        stats_text = f"μ={mean:.2f} us\nσ={std:.2f} us\nMin={data.min():.2f}\nMax={data.max():.2f}"
        ax.text(
            0.98,
            0.97,
            stats_text,
            transform=ax.transAxes,
            verticalalignment="top",
            horizontalalignment="right",
            bbox=dict(boxstyle="round", facecolor="wheat", alpha=0.5),
            fontsize=8,
        )

    # 隐藏多余的子图
    if len(time_labels) < len(axes):
        axes[-1].axis("off")

    plt.tight_layout()

    # 保存图片
    output_file = f"distribution/{folder_name}_time_distribution.png"
    plt.savefig(output_file, dpi=300, bbox_inches="tight")
    print(f"\n正态分布图已保存至: {output_file}")

    # 显示图片
    # plt.show()  # 如果需要显示图片,取消注释这行


def analyze_folder(folder_path: str) -> None:
    """
    分析指定文件夹下的所有decode文件

    Args:
        folder_path: 文件夹路径
    """
    # 查找所有decode文件，支持两种格式：
    # 格式1: *_decode.txt
    # 格式2: *.txt (纯数字文件名)
    pattern1 = os.path.join(folder_path, "*_decode.txt")
    pattern2 = os.path.join(folder_path, "*.txt")

    files1 = glob.glob(pattern1)
    files2 = glob.glob(pattern2)

    # 合并并去重，优先使用pattern1的结果
    files = files1 if files1 else files2
    files = sorted(files)

    if not files:
        print(f"在文件夹 {folder_path} 中没有找到匹配的文件")
        return

    print(f"找到 {len(files)} 个decode文件\n")
    print("=" * 80)

    # 统计数据
    total_files = len(files)
    success_count = 0
    fail_count = 0

    # 存储所有时间数据
    all_times = {"corner_detect": [], "nms": [], "dbscan": [], "decode": []}

    # 存储每个文件的总时间
    total_times = []

    # 解析每个文件
    failed_files = []
    for filepath in files:
        filename = os.path.basename(filepath)
        success, times = parse_decode_file(filepath)

        if success:
            success_count += 1

            # 收集各项时间
            for key in all_times.keys():
                if key in times:
                    all_times[key].append(times[key])

            # 计算该文件的总时间
            file_total = sum(times.values())
            total_times.append(file_total)
        else:
            fail_count += 1
            failed_files.append(filename)

    # 输出成功率
    print("【成功率统计】")
    print(f"总文件数: {total_files}")
    print(f"成功 (Readed): {success_count}")
    print(f"失败 (NoRead): {fail_count}")
    if total_files > 0:
        success_rate = (success_count / total_files) * 100
        print(f"成功率: {success_rate:.2f}%")
    print()

    if failed_files:
        print("失败文件列表:")
        for f in failed_files:
            print(f"  - {f}")
        print()

    # 输出时间统计
    if success_count > 0:
        print("=" * 80)
        print("【各项时间统计 (单位: us)】")
        print()

        time_labels = {
            "corner_detect": "Corner Detect",
            "nms": "NMS",
            "dbscan": "DBSCAN",
            "decode": "Decode",
        }

        for key, label in time_labels.items():
            if all_times[key]:
                avg_time = sum(all_times[key]) / len(all_times[key])
                max_time = max(all_times[key])
                min_time = min(all_times[key])

                # 计算正态分布统计参数
                stats_params = calculate_normal_distribution_stats(all_times[key])

                print(f"{label} Time:")
                print(f"  平均值: {avg_time:.2f} us ({avg_time/1000:.2f} ms)")
                print(f"  最大值: {max_time:.2f} us ({max_time/1000:.2f} ms)")
                print(f"  最小值: {min_time:.2f} us ({min_time/1000:.2f} ms)")
                if stats_params:
                    print(f"  标准差: {stats_params['std']:.2f} us")
                    print(f"  方差: {stats_params['variance']:.2f}")
                    print(f"  中位数: {stats_params['median']:.2f} us")
                    if stats_params["shapiro_p"] > 0:
                        print(
                            f"  正态性检验 (Shapiro-Wilk): 统计量={stats_params['shapiro_stat']:.4f}, p值={stats_params['shapiro_p']:.4f}"
                        )
                        if stats_params["shapiro_p"] > 0.05:
                            print(f"  → 数据符合正态分布 (p > 0.05)")
                        else:
                            print(f"  → 数据可能不符合正态分布 (p ≤ 0.05)")
                print()

        print("=" * 80)
        print("【总时间统计 (单位: us)】")
        print()

        if total_times:
            avg_total = sum(total_times) / len(total_times)
            max_total = max(total_times)
            min_total = min(total_times)

            # 计算总时间的正态分布统计参数
            total_stats = calculate_normal_distribution_stats(total_times)

            print(f"单个文件总时间 (corner_detect + NMS + DBSCAN + decode):")
            print(f"  平均值: {avg_total:.2f} us ({avg_total/1000:.2f} ms)")
            print(f"  最大值: {max_total:.2f} us ({max_total/1000:.2f} ms)")
            print(f"  最小值: {min_total:.2f} us ({min_total/1000:.2f} ms)")
            if total_stats:
                print(f"  标准差: {total_stats['std']:.2f} us")
                print(f"  方差: {total_stats['variance']:.2f}")
                print(f"  中位数: {total_stats['median']:.2f} us")
                if total_stats["shapiro_p"] > 0:
                    print(
                        f"  正态性检验 (Shapiro-Wilk): 统计量={total_stats['shapiro_stat']:.4f}, p值={total_stats['shapiro_p']:.4f}"
                    )
                    if total_stats["shapiro_p"] > 0.05:
                        print(f"  → 数据符合正态分布 (p > 0.05)")
                    else:
                        print(f"  → 数据可能不符合正态分布 (p ≤ 0.05)")
            print()

        print("=" * 80)
        print("【汇总信息】")
        print()
        print(f"分析的成功文件数: {success_count}")
        print(
            f"所有文件总处理时间: {sum(total_times):.2f} us ({sum(total_times)/1000:.2f} ms)"
        )
        if total_times:
            print(f"平均每个文件: {avg_total:.2f} us ({avg_total/1000:.2f} ms)")

        # 生成正态分布图
        print()
        print("=" * 80)
        print("【正态分布分析】")
        print()
        folder_name = os.path.basename(folder_path.rstrip("/\\"))
        plot_normal_distribution(all_times, total_times, folder_name)
    else:
        print("没有成功的文件可以分析")

    print("=" * 80)


def main():
    """主函数"""
    import sys

    if len(sys.argv) > 1:
        folder_path = sys.argv[1]
    else:
        # 默认使用images文件夹
        script_dir = os.path.dirname(os.path.abspath(__file__))
        parent_dir = os.path.dirname(script_dir)
        folder_path = os.path.join(parent_dir, "images")

    if not os.path.isdir(folder_path):
        print(f"错误: 文件夹 {folder_path} 不存在")
        return

    print(f"分析文件夹: {folder_path}")
    print()

    analyze_folder(folder_path)


if __name__ == "__main__":
    main()
