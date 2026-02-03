#!/usr/bin/env python3

import time
from loguru import logger
from canopen.network import Network

from . import Cia402Servo

class LeadshineServo(Cia402Servo):
    """ 雷赛伺服控制实例 """

    def __init__(self, network: Network, sync_time: float, config: dict):
        super().__init__(network, sync_time, config, '../cia402/ISV2-CAN系列设备描述文件.eds')
        self.cfg_home_speed = config['home speed']
        self.cfg_home_torque = config['home torque']
        self.cfg_home_offset = config['home offset']

    def home_reset(self, model: int) -> None:
        """ 执行回原点动作 """

        logger.info(f"node id {self.cfg_nodeid} home start.")

        # 限位检测值
        self.canopen_node.sdo['P5.39'].raw = round(self.cfg_home_torque * 0.1)                  # 检测扭矩, 额定值的百分比
        self.canopen_node.sdo['P5.37'].raw = 7                                                  # 检测时间, 单位ms

        # 设置回原点速度
        self.canopen_node.sdo['homing speeds'][2].raw = round(self.cfg_home_speed * self.cfg_coefficient)
        self.canopen_node.sdo['homing speeds'][1].raw = round(self.cfg_home_speed * self.cfg_coefficient)

        # 设置回原点加速度
        self.canopen_node.sdo['homing acceleration'].raw = round(self.cfg_acc * self.cfg_coefficient * 0.2)

        # 设置回原点模式和零点偏移值
        self.canopen_node.sdo['homing methode'].raw = model
        self.canopen_node.sdo['homing offset'].raw = round(self.cfg_home_offset * self.cfg_coefficient)


        self.canopen_node.op_mode = 'HOMING'
        self.enable()
        time.sleep(0.1)

        # 开始流程
        self.canopen_node.controlword = 0x0F    # does not block
        self.canopen_node.check_statusword()
        self.canopen_node.controlword = 0x1F    # does not block
        self.canopen_node.check_statusword()

        while not self.is_home_ok():
            position = self.get_actual_position()
            logger.info(f"node id {self.cfg_nodeid}, homing, position actual value {position}mm.")
            time.sleep(0.1)

        # 流程结束
        self.canopen_node.controlword = 0x0F    # does not block
        time.sleep(0.5)
        self.canopen_node.op_mode = self.cfg_control_mode
        logger.info(f"node id {self.cfg_nodeid}, is home ok")

    def home_reset_of_positive_hard_limit(self) -> None:
        """ 使用正硬限位作为原点, 回零模式 -5 """
        self.home_reset(-5)

    def home_reset_of_negative_hard_limit(self) -> None:
        """ 使用负硬限位作为原点, 回零模式 -6 """
        self.home_reset(-6)

    def home_reset_of_positive_sensor_limit(self) -> None:
        """ 使用正限位传感器作为原点, 回零模式 18 """
        self.home_reset(18)

    def home_reset_of_negative_sensor_limit(self) -> None:
        """ 使用负限位传感器作为原点, 回零模式 17 """
        self.home_reset(17)

