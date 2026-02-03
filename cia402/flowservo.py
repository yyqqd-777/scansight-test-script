#!/usr/bin/env python3

import time
from loguru import logger
from canopen.network import Network

from . import Cia402Servo

class FlowServo(Cia402Servo):
    """ 心流伺服控制实例 """

    def __init__(self, network: Network, sync_time: float, config: dict,eds='../cia402/flowservo.eds'):
        super().__init__(network, sync_time, config, eds)
        self.cfg_home_speed = config['home speed']
        self.cfg_home_torque = config['home torque']
        self.cfg_home_offset = config['home offset']

    def home_reset(self, model: int) -> None:
        """ 执行回原点动作 """

        logger.info(f"node id {self.cfg_nodeid} home start.")

        # 限位检测值
        self.canopen_node.sdo['block'][1].raw = round(self.cfg_home_torque * -1)            # -1 代表额定扭矩的千分比
        self.canopen_node.sdo['block'][2].raw = 50

        # 设置回原点速度
        self.canopen_node.sdo['homing speeds']['speed during search for zero'].raw = round(self.cfg_home_speed * self.cfg_coefficient * 0.2)
        self.canopen_node.sdo['homing speeds']['speed during search for switch'].raw = round(self.cfg_home_speed * self.cfg_coefficient)

        # 设置回原点模式和零点偏移值
        self.canopen_node.sdo['homing method'].raw = model
        self.canopen_node.sdo['home offset'].raw = round(self.cfg_home_offset * self.cfg_coefficient)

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

    def home_reset_of_current_position(self):
        """ 以当前位置作为原点, 回零模式 35 """
        self.home_reset(35)

    def home_reset_of_positive_hard_limit(self):
        """ 使用正硬限位作为原点, 回零模式 -18 """
        self.home_reset(-18)

    def home_reset_of_negative_hard_limit(self):
        """ 使用负硬限位作为原点, 回零模式 -17 """
        self.home_reset(-17)

    def home_reset_of_positive_sensor_limit(self):
        """ 使用正极限传感器作为原点, 回零模式 18 """
        self.home_reset(18)

    def home_reset_of_negative_sensor_limit(self):
        """ 使用负极限传感器作为原点, 回零模式 17 """
        self.home_reset(17)

    def home_reset_of_home_switch_21(self) -> None:
        """ 使用原点传感器作为原点, 传感器触发了朝正向走, 传感器没触发超负向走, 回零模式 21 """
        self.home_reset(21)

    def set_di3_function(self, enable: bool, inverted: bool = False) -> None:
        """ 设置ID3功能数据 """
        if enable:
            _special_function = self.canopen_node.sdo['digital input control']['special function enable'].raw
            _input_inverted = self.canopen_node.sdo['digital input control']['input inverted'].raw
            if inverted:
                self.canopen_node.sdo['digital input control']['input inverted'].raw = _input_inverted | 0x04
            else:
                self.canopen_node.sdo['digital input control']['input inverted'].raw = _input_inverted & (~0x04)
            self.canopen_node.sdo['digital input control']['special function enable'].raw = _special_function | 0x04
