#!/usr/bin/env python3
"""
解析 UdpImageSender::sendDecodeResult 发送的解码结果数据

使用示例：
    # 在 UDP 接收程序中使用
    import socket
    from decode_result_parser import DecodeResultParser

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(('0.0.0.0', 12345))

    parser = DecodeResultParser()

    while True:
        data, addr = sock.recvfrom(65535)
        if parser.parse(data):
            parser.print_summary()
            # 或者获取结构化数据进行进一步处理
            summary = parser.get_summary()
            if summary['time_info']:
                print(f"解码耗时: {summary['time_info'].decode_time} us")
"""

import re
from typing import List, Tuple, Optional, Dict
from dataclasses import dataclass


IMG_TYPE_NONE = 0
IMG_TYPE_ORI = 1
IMG_TYPE_CROP = 2

DATA_TYPE_NONE = 0
DATA_TYPE_IMAGE_DATA = 1
DATA_TYPE_RESULT_DATA = 2


@dataclass
class Corner:
    """角点数据"""

    x: int
    y: int

    def __repr__(self):
        return f"Corner(x={self.x}, y={self.y})"


@dataclass
class Point:
    """点数据 - 对应 C++ Point 类"""

    x: int
    y: int

    def __repr__(self):
        return f"Point(x={self.x}, y={self.y})"


@dataclass
class TimeInfo:
    """时间信息"""

    decode_success: bool
    corner_detect_time: int  # 单位: 微秒
    nms_time: int
    dbscan_time: int
    decode_time: int

    def __repr__(self):
        status = "Success" if self.decode_success else "Fail"
        return (
            f"TimeInfo(status={status}, "
            f"corner_detect={self.corner_detect_time}us, "
            f"nms={self.nms_time}us, "
            f"dbscan={self.dbscan_time}us, "
            f"decode={self.decode_time}us)"
        )


@dataclass
class Cluster:
    """聚类数据"""

    cluster_id: int
    points: List[Point]

    def __repr__(self):
        return f"Cluster(id={self.cluster_id}, points={len(self.points)})"


class DecodeResultParser:
    """解析 DecodeResult 数据的类"""

    def __init__(self):
        self.time_info: Optional[TimeInfo] = None
        self.corners: List[Corner] = []
        self.nms_corners: List[Corner] = []
        self.clusters: List[Cluster] = []

    def parse(self, data: bytes) -> bool:
        """
        解析从 UDP 接收到的数据

        Args:
            data: 接收到的原始字节数据

        Returns:
            解析是否成功
        """
        try:
            # 将字节转换为字符串
            text = data.decode("utf-8", errors="ignore")

            # 检查是否有长度前缀
            lines = text.split("\n", 1)
            if len(lines) >= 2 and lines[0].isdigit():
                # 跳过长度前缀
                content = lines[1]
            else:
                content = text

            # 重置数据
            self.time_info = None
            self.corners = []
            self.nms_corners = []
            self.clusters = []

            # 解析各个部分
            self._parse_time_info(content)
            self._parse_corners(content)
            self._parse_nms_corners(content)
            self._parse_clusters(content)

            return True

        except Exception as e:
            print(f"解析错误: {e}")
            return False

    def _parse_time_info(self, text: str) -> None:
        """解析时间信息"""
        # 查找 TIME_INFO 部分
        time_pattern = r"TIME_INFO\s*:\s*\n"
        match = re.search(time_pattern, text)
        if not match:
            return

        # 提取解码状态
        success_match = re.search(r"Decode Success", text)
        decode_success = success_match is not None

        # 提取各个时间
        corner_match = re.search(r"corner detect time:\s*(\d+)\s*us", text)
        nms_match = re.search(r"NMS time:\s*(\d+)\s*us", text)
        dbscan_match = re.search(r"DBSCAN time:\s*(\d+)\s*us", text)
        decode_match = re.search(r"decode time:\s*(\d+)\s*us", text)

        if corner_match and nms_match and dbscan_match and decode_match:
            self.time_info = TimeInfo(
                decode_success=decode_success,
                corner_detect_time=int(corner_match.group(1)),
                nms_time=int(nms_match.group(1)),
                dbscan_time=int(dbscan_match.group(1)),
                decode_time=int(decode_match.group(1)),
            )

    def _parse_corners(self, text: str) -> None:
        """解析角点信息"""
        corners_pattern = r"CORNERS\s*:\s*\n(.*?)(?=NMS_CORNERS|CLUSTERS|$)"
        match = re.search(corners_pattern, text, re.DOTALL)
        if not match:
            return

        corners_text = match.group(1)
        # 匹配 (x, y) 格式的点
        point_pattern = r"\((\d+),\s*(\d+)\)"
        for m in re.finditer(point_pattern, corners_text):
            x, y = int(m.group(1)), int(m.group(2))
            self.corners.append(Corner(x=x, y=y))

    def _parse_nms_corners(self, text: str) -> None:
        """解析 NMS 角点信息"""
        nms_pattern = r"NMS_CORNERS\s*:\s*\n(.*?)(?=CLUSTERS|$)"
        match = re.search(nms_pattern, text, re.DOTALL)
        if not match:
            return

        nms_text = match.group(1)
        # 匹配 (x, y) 格式的点
        point_pattern = r"\((\d+),\s*(\d+)\)"
        for m in re.finditer(point_pattern, nms_text):
            x, y = int(m.group(1)), int(m.group(2))
            self.nms_corners.append(Corner(x=x, y=y))

    def _parse_clusters(self, text: str) -> None:
        """解析聚类信息"""
        clusters_pattern = r"CLUSTERS\s*:\s*\n(.*)"
        match = re.search(clusters_pattern, text, re.DOTALL)
        if not match:
            return

        clusters_text = match.group(1)

        # 按 Cluster 分割
        cluster_blocks = re.split(r"Cluster\s+(\d+):", clusters_text)

        # cluster_blocks[0] 是空的，之后是 [id1, content1, id2, content2, ...]
        for i in range(1, len(cluster_blocks), 2):
            if i + 1 >= len(cluster_blocks):
                break

            cluster_id = int(cluster_blocks[i])
            cluster_content = cluster_blocks[i + 1]

            # 解析点 - 匹配 C++ Point::toString() 输出的格式 "( x , y )"
            points = []
            # Point::toString() 格式: "( %i , %i )" - 注意空格
            point_pattern = r"\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)"

            for m in re.finditer(point_pattern, cluster_content):
                x, y = int(m.group(1)), int(m.group(2))
                points.append(Point(x=x, y=y))

            if points:
                self.clusters.append(Cluster(cluster_id=cluster_id, points=points))

    def get_summary(self) -> Dict:
        """
        获取解析结果的摘要

        Returns:
            包含所有解析数据的字典
        """
        return {
            "time_info": self.time_info,
            "corners_count": len(self.corners),
            "nms_corners_count": len(self.nms_corners),
            "clusters_count": len(self.clusters),
            "corners": self.corners,
            "nms_corners": self.nms_corners,
            "clusters": self.clusters,
        }

    def print_summary(self) -> None:
        """打印解析结果的摘要"""
        print("=" * 60)
        print("解码结果摘要")
        print("=" * 60)

        if self.time_info:
            print(f"\n时间信息:")
            print(f"  解码状态: {'成功' if self.time_info.decode_success else '失败'}")
            print(f"  角点检测时间: {self.time_info.corner_detect_time} us")
            print(f"  NMS 时间: {self.time_info.nms_time} us")
            print(f"  DBSCAN 时间: {self.time_info.dbscan_time} us")
            print(f"  解码时间: {self.time_info.decode_time} us")
            print(
                f"  总时间: {self.time_info.corner_detect_time + self.time_info.nms_time + self.time_info.dbscan_time + self.time_info.decode_time} us"
            )

        print(f"\n角点数量: {len(self.corners)}")
        if self.corners and len(self.corners) <= 10:
            for corner in self.corners:
                print(f"  {corner}")
        elif self.corners:
            print(f"  (显示前10个)")
            for corner in self.corners[:10]:
                print(f"  {corner}")

        print(f"\nNMS 角点数量: {len(self.nms_corners)}")
        if self.nms_corners and len(self.nms_corners) <= 10:
            for corner in self.nms_corners:
                print(f"  {corner}")
        elif self.nms_corners:
            print(f"  (显示前10个)")
            for corner in self.nms_corners[:10]:
                print(f"  {corner}")

        print(f"\n聚类数量: {len(self.clusters)}")
        for cluster in self.clusters:
            print(f"  Cluster {cluster.cluster_id}: {len(cluster.points)} 个点")
            if cluster.points and len(cluster.points) <= 5:
                for point in cluster.points:
                    print(f"    {point}")
            elif cluster.points:
                print(f"    (显示前5个)")
                for point in cluster.points[:5]:
                    print(f"    {point}")

        print("=" * 60)


def example_usage():
    """示例用法"""
    # 模拟接收到的数据 - 使用 C++ Point::toString() 实际格式 "( x , y )"
    sample_data = """123
TIME_INFO :
   Decode Success
   corner detect time: 1234 us
   NMS time: 567 us
   DBSCAN time: 890 us
   decode time: 432 us
CORNERS :
(10, 20), (30, 40), (50, 60),
NMS_CORNERS :
(15, 25), (35, 45),
CLUSTERS :
Cluster 1:
( 100 , 200 ) ( 110 , 210 ) ( 120 , 220 )
Cluster 2:
( 300 , 400 ) ( 310 , 410 )
"""

    parser = DecodeResultParser()
    if parser.parse(sample_data.encode('utf-8')):
        parser.print_summary()

        # 也可以获取字典格式的数据
        summary = parser.get_summary()
        print(f"\n字典格式数据: {summary}")


if __name__ == "__main__":
    example_usage()
