# data_analyzer.py
from loguru import logger


class DataAnalyzer:
    def __init__(self, timeout_threshold_ms=15):
        # ===== 总体统计 =====
        self.total_scan_count = 0

        # ===== UDP 统计 =====
        self.udp_total = 0
        self.udp_noread_count = 0
        self.udp_timestamps = set()

        # ===== CAN 统计 =====
        self.can_total = 0
        self.can_timestamps = set()

        # ===== 超时分析 =====
        self.last_exposure_ts = None
        self.scan_timeout_count = 0
        self.timeout_threshold_ms = timeout_threshold_ms

        # ===== 漏发统计 =====
        self.can_missing_count = 0
        self.udp_missing_count = 0

    # ================= UDP 数据处理 =================
    def handle_udp_data(self, timestamp_ms, status):
        """
        :param timestamp_ms: 曝光开始时间戳 / 解码时间戳（ms）
        :param status: 解码状态，如 'OK' / 'NOREAD'
        """
        self.udp_total += 1
        self.total_scan_count += 1
        self.udp_timestamps.add(timestamp_ms)

        if status == "NOREAD":
            self.udp_noread_count += 1

        self._check_timeout(timestamp_ms)

    def _check_timeout(self, timestamp_ms):
        if self.last_exposure_ts is None:
            self.last_exposure_ts = timestamp_ms
            return

        interval = timestamp_ms - self.last_exposure_ts
        if interval > self.timeout_threshold_ms:
            self.scan_timeout_count += 1
            logger.warning(
                f"扫码超时：相邻曝光间隔 {interval} ms"
            )

        self.last_exposure_ts = timestamp_ms

    # ================= CAN 数据处理 =================
    def handle_can_data(self, timestamp_ms):
        """
        :param timestamp_ms: CAN 中携带的时间戳（ms）
        """
        self.can_total += 1
        self.can_timestamps.add(timestamp_ms)

    # ================= 统计与对比 =================
    def analyze_udp(self):
        if self.total_scan_count == 0:
            return

        noread_ratio = self.udp_noread_count / self.total_scan_count
        timeout_ratio = self.scan_timeout_count / self.total_scan_count

        logger.info(
            f"[UDP分析] 扫码总数={self.total_scan_count} | "
            f"NOREAD={self.udp_noread_count} ({noread_ratio:.2%}) | "
            f"超时={self.scan_timeout_count} ({timeout_ratio:.2%})"
        )

    def compare_udp_can(self):
        """
        UDP / CAN 时间戳对比分析
        """
        all_timestamps = self.udp_timestamps | self.can_timestamps
        if not all_timestamps:
            return

        can_missing = 0
        udp_missing = 0

        for ts in all_timestamps:
            if ts in self.udp_timestamps and ts not in self.can_timestamps:
                can_missing += 1
            if ts in self.can_timestamps and ts not in self.udp_timestamps:
                udp_missing += 1

        self.can_missing_count = can_missing
        self.udp_missing_count = udp_missing

        total = len(all_timestamps)

        logger.info(
            f"[一致性分析] 总时间戳={total} | "
            f"CAN漏发={can_missing} ({can_missing/total:.2%}) | "
            f"UDP漏发={udp_missing} ({udp_missing/total:.2%})"
        )
