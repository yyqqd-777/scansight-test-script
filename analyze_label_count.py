#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分析app.log中Label出现次数的脚本
按照需求文件格式生成Excel测试结果
"""

import re
from collections import Counter
from datetime import datetime

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill

    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False
    print("警告: 未安装openpyxl库,将生成txt格式文件")
    print("安装命令: pip install openpyxl")


def analyze_log_file(log_file_path):
    """
    分析日志文件,统计每一轮中各Label的出现次数
    以"DM Print Thread Started"和"DM Print Thread Ended"为分割线

    Args:
        log_file_path: 日志文件路径

    Returns:
        列表,每个元素是一个字典,包含该轮的Label统计信息
    """
    # 修改正则表达式,只提取Label后的数字码值(如000000, 000001等)
    label_pattern = re.compile(r"Label:\s+(\d+)")
    start_pattern = re.compile(r"DM Print Thread Started")
    end_pattern = re.compile(r"DM Print Thread Ended")

    rounds_data = []  # 存储所有轮次的数据
    current_round = None  # 当前轮次的Counter
    in_round = False  # 是否在一轮中

    try:
        with open(log_file_path, "r", encoding="utf-8") as f:
            for line in f:
                # 检测轮次开始
                if start_pattern.search(line):
                    in_round = True
                    current_round = Counter()
                    continue

                # 检测轮次结束
                if end_pattern.search(line):
                    if in_round and current_round is not None:
                        rounds_data.append(current_round)
                    in_round = False
                    current_round = None
                    continue

                # 在轮次中,统计Label
                if in_round and current_round is not None:
                    match = label_pattern.search(line)
                    if match:
                        label = match.group(1)
                        # 只统计非空Label
                        if label.strip():
                            current_round[label] += 1

        # 如果最后一轮没有结束标记,也加入
        if in_round and current_round is not None and len(current_round) > 0:
            rounds_data.append(current_round)

    except FileNotFoundError:
        print(f"错误: 找不到文件 {log_file_path}")
        return []
    except Exception as e:
        print(f"错误: 读取文件时出错 - {e}")
        return []

    return rounds_data


def generate_result_file(label_counts, output_file_path):
    """
    生成测试结果文件,按照需求文件格式(横置表格,使用制表符分隔)

    Args:
        label_counts: Counter对象,包含Label统计信息
        output_file_path: 输出文件路径
    """
    try:
        with open(output_file_path, "w", encoding="utf-8") as f:
            # 按Label排序(自然排序)
            sorted_labels = sorted(label_counts.keys())

            # 写入第一行:码值 (使用制表符分隔)
            f.write("码值")
            for label in sorted_labels:
                f.write(f"\t{label}")
            f.write("\n")

            # 写入第二行:次数 (使用制表符分隔)
            f.write("次数")
            for label in sorted_labels:
                count = label_counts[label]
                f.write(f"\t{count}")
            f.write("\n")

        print(f"结果已成功写入: {output_file_path}")
        print(f"共统计 {len(label_counts)} 个不同的Label")
        print(f"总计出现次数: {sum(label_counts.values())}")

    except Exception as e:
        print(f"错误: 写入文件时出错 - {e}")


def generate_excel_file(rounds_data, output_file_path):
    """
    生成Excel格式的测试结果文件,包含所有轮次的统计

    Args:
        rounds_data: 列表,每个元素是一个Counter对象,包含该轮的Label统计
        output_file_path: 输出文件路径
    """
    if not OPENPYXL_AVAILABLE:
        print("错误: 需要openpyxl库才能生成Excel文件")
        print("安装命令: pip install openpyxl")
        return

    if not rounds_data:
        print("错误: 没有数据可以写入")
        return

    try:
        # 创建工作簿
        wb = Workbook()
        ws = wb.active
        ws.title = "Label统计"

        # 收集所有出现过的Label并排序
        all_labels = set()
        for round_counter in rounds_data:
            all_labels.update(round_counter.keys())
        sorted_labels = sorted(all_labels)

        # 设置样式
        header_fill = PatternFill(
            start_color="4472C4", end_color="4472C4", fill_type="solid"
        )
        header_font = Font(bold=True, color="FFFFFF", size=11)
        center_alignment = Alignment(horizontal="center", vertical="center")
        round_fill = PatternFill(
            start_color="D9E1F2", end_color="D9E1F2", fill_type="solid"
        )

        # 写入表头第一行:轮数
        ws.cell(row=1, column=1, value="轮数")
        ws.cell(row=1, column=1).alignment = center_alignment

        # 写入表头第一行:码值
        ws.cell(row=1, column=2, value="码值")
        ws.cell(row=1, column=2).alignment = center_alignment

        # 写入所有Label作为列标题
        for idx, label in enumerate(sorted_labels, start=3):
            cell = ws.cell(row=1, column=idx, value=label)
            cell.alignment = center_alignment

        # 写入每一轮的数据
        for round_num, round_counter in enumerate(rounds_data, start=1):
            row = round_num + 1

            # 轮数列
            cell = ws.cell(row=row, column=1, value=round_num)
            cell.font = Font(bold=True)
            cell.alignment = center_alignment

            # 码值列(显示"解码成功次数")
            cell = ws.cell(row=row, column=2, value="解码成功次数")
            cell.font = Font(bold=True)
            cell.alignment = center_alignment

            # 写入每个Label的计数
            for idx, label in enumerate(sorted_labels, start=3):
                count = round_counter.get(label, 0)
                cell = ws.cell(row=row, column=idx, value=count)
                cell.alignment = center_alignment

        # 自动调整列宽
        for column in ws.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    if cell.value:
                        if len(str(cell.value)) > max_length:
                            max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max(max_length + 2, 8), 20)
            ws.column_dimensions[column_letter].width = adjusted_width

        # 保存文件
        wb.save(output_file_path)

        print(f"Excel结果已成功写入: {output_file_path}")
        print(f"共统计 {len(rounds_data)} 轮")
        print(f"共有 {len(sorted_labels)} 个不同的Label")

        # 统计总次数
        total_count = sum(sum(round_counter.values()) for round_counter in rounds_data)
        print(f"总计Label出现次数: {total_count}")

    except Exception as e:
        print(f"错误: 写入Excel文件时出错 - {e}")
        import traceback

        traceback.print_exc()


def main():
    # 配置文件路径
    log_file = "app.log"
    output_file = f"测试结果_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

    print("=" * 60)
    print("Label统计分析工具 - 按轮次统计")
    print("=" * 60)
    print(f"分析文件: {log_file}")
    print(f"输出文件: {output_file}")
    print("-" * 60)

    # 分析日志文件
    rounds_data = analyze_log_file(log_file)

    if rounds_data:
        # 生成Excel结果文件
        generate_excel_file(rounds_data, output_file)

        # 在控制台显示统计信息
        print("\n各轮统计详情:")
        print("-" * 60)
        for round_num, round_counter in enumerate(rounds_data, start=1):
            print(f"\n第 {round_num} 轮:")
            sorted_labels = sorted(round_counter.keys())
            for label in sorted_labels:
                print(f"  {label:30} {round_counter[label]:>5} 次")
    else:
        print("未找到任何Label数据或未检测到轮次")

    print("=" * 60)


if __name__ == "__main__":
    main()
