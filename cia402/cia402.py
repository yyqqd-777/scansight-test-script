#!/usr/bin/env python3

import time
from threading import Thread
from loguru import logger
from canopen.network import Network
from canopen.profiles.p402 import BaseNode402, State402

class Cia402Servo:
    """ canopen402 控制实例 """

    def __init__(self, network: Network, sync_time: float, config: dict, eds: str) -> None:
        self.network            = network
        self.sync_time          = sync_time
        self.cfg_nodeid         = config['nodeid']
        self.cfg_control_mode   = config['control mode']
        self.cfg_acc            = config['acceleration']
        self.cfg_dec            = config['deceleration']
        self.cfg_max_velocity   = config['max velocity']
        self.cfg_coefficient    = config['coefficient']
        self.cfg_direction      = config['direction']
        self.canopen_node       = BaseNode402(self.cfg_nodeid, eds)
        self.canopen_node.sdo.MAX_RETRIES = 3
        self.network.add_node(self.canopen_node)
        self.fault_flag         = False         # 默认没有任何错误
        self.init_flag          = True          # 上电初始化标志

        self.target_position = None             # mm
        self.reached_target_point = None        # 细分

    def set_fault(self) -> None:
        """ 代码中检测到异常, 主动设置错误标志 """
        if not self.init_flag:
            self.fault_flag = True
            logger.error(f"node id {self.cfg_nodeid}, took place fault.")

    def set_init_succeed_flag(self) -> None:
        """ 初始化成功, 改变初始化标志 """
        self.init_flag = False

    def is_fault(self) -> bool:
        """ 判断是否存在错误 """
        error_code = self.canopen_node.tpdo[1]['error code'].raw
        return error_code != 0 or self.fault_flag

    def _get_error(self):
        """ 获取伺服错误 """
        while True:
            error_code = self.canopen_node.tpdo[1]['error code'].raw
            if error_code != 0:
                logger.error(f"node id {self.cfg_nodeid} error_code {hex(error_code)}")
            time.sleep(1)

    def _init_pdo(self):
        """ 初始化 pdo """
        self.canopen_node.tpdo.read()
        self.canopen_node.rpdo.read()
        for i in range(4):
            self.canopen_node.tpdo[i+1].clear()
            self.canopen_node.tpdo[i+1].trans_type = 255
            self.canopen_node.tpdo[i+1].enabled = False
            self.canopen_node.rpdo[i+1].clear()
            self.canopen_node.rpdo[i+1].trans_type = 255
            self.canopen_node.rpdo[i+1].enabled = False
        self.canopen_node.tpdo[1].add_variable('error code')
        self.canopen_node.tpdo[1].add_variable('status word')
        self.canopen_node.tpdo[1].add_variable('torque actual value')
        self.canopen_node.tpdo[1].add_variable('modes of operation display')
        self.canopen_node.tpdo[1].trans_type = 1
        self.canopen_node.tpdo[1].enabled = True
        self.canopen_node.tpdo[2].add_variable('position actual value')
        self.canopen_node.tpdo[2].add_variable('velocity actual value')
        self.canopen_node.tpdo[2].trans_type = 1
        self.canopen_node.tpdo[2].enabled = True
        self.canopen_node.rpdo[1].add_variable('control word')
        self.canopen_node.rpdo[1].trans_type = 254
        self.canopen_node.rpdo[1].enabled = True
        match self.cfg_control_mode:
            case 'PROFILED POSITION':
                self.canopen_node.rpdo[2].add_variable('target position')
                self.canopen_node.rpdo[2].add_variable('profile velocity')
                self.canopen_node.rpdo[2].trans_type = 254
                self.canopen_node.rpdo[2].enabled = True
            case 'PROFILED VELOCITY':
                self.canopen_node.rpdo[2].add_variable('target velocity')
                self.canopen_node.rpdo[2].trans_type = 1
                self.canopen_node.rpdo[2].enabled = True
            case 'INTERPOLATED POSITION':
                self.canopen_node.rpdo[2].add_variable('interpolation data record', '1st setpoint')
                self.canopen_node.rpdo[2].trans_type = 1
                self.canopen_node.rpdo[2].enabled = True
        self.canopen_node.tpdo.save()
        self.canopen_node.rpdo.save()

    def canopen_init(self):
        """ canopen 初始化 """
        logger.info(f"node id {self.cfg_nodeid} canopen_init.")
        self.canopen_node.sdo['control word'].raw = 0x00
        time.sleep(0.2)
        self.canopen_node.nmt.state = 'RESET'
        self.canopen_node.nmt.wait_for_bootup(15)
        logger.info(f"node id {self.cfg_nodeid} nmt state {self.canopen_node.nmt.state}")
        time.sleep(0.1)
        self.canopen_node.nmt.state = 'OPERATIONAL'
        # self.canopen_node.sdo[0x1006].raw = round(self.sync_time * 1000000)
        self._init_pdo()

        error_thread = Thread(target=self._get_error)
        error_thread.start()

    def init_402(self):
        """ 初始化 402相关 """
        logger.info(f"node id {self.cfg_nodeid} init_402.")
        self.canopen_node.setup_402_state_machine()

        match self.cfg_control_mode:
            case 'PROFILED POSITION':
                # 协议位置模式
                self.target_velocity = self.cfg_max_velocity
                self.canopen_node.op_mode = 'PROFILED POSITION'
                self.set_profile_acc_dec(self.cfg_acc, self.cfg_dec)
            case 'PROFILED VELOCITY':
                # 协议速度模式
                self.canopen_node.op_mode = 'PROFILED VELOCITY'
                self.set_profile_acc_dec(self.cfg_acc, self.cfg_dec)
                self.canopen_node.sdo['max profile velocity'].raw = round(self.cfg_max_velocity * self.cfg_coefficient)
            case 'INTERPOLATED POSITION':
                # 插补位置模式
                self.canopen_node.op_mode = 'INTERPOLATED POSITION'
                self.canopen_node.sdo['interpolation time record']['interpolation time period value'].raw = round(self.sync_time * 1000)

    def register_pdo_callback(self, _callback) -> None:
        """ 注册回调函数 """
        self.canopen_node.tpdo[2].add_callback(_callback)

    def remove_pdo_callback(self, _callback) -> None:
        """ 反注册回调函数 """
        self.canopen_node.tpdo[2].remove_callback(_callback)

    def set_profile_acc_dec(self, profile_acceleration: float, profile_deceleration: float) -> None:
        """ 设置加速度和减速, 单位mm """
        self.cfg_acc = profile_acceleration
        self.cfg_dec = profile_deceleration
        self.canopen_node.sdo['profile acceleration'].raw = round(profile_acceleration * self.cfg_coefficient)
        self.canopen_node.sdo['profile deceleration'].raw = round(profile_deceleration * self.cfg_coefficient)

    def enable(self) -> None:
        """ 电机 enable """
        self.canopen_node.state = 'OPERATION ENABLED'

    def disable(self) -> None:
        """ 电机 disable """
        self.canopen_node.state = 'SWITCHED ON'

    def get_actual_position(self) -> float:
        """ 获取实际位置, 单位mm """
        current_position = self.canopen_node.tpdo[2]['position actual value'].raw
        return current_position / self.cfg_coefficient * self.cfg_direction

    def get_actual_velocity(self) -> float:
        """ 获取实际速度, 单位mm/s """
        current_velocity = self.canopen_node.tpdo[2]['velocity actual value'].raw
        return current_velocity / self.cfg_coefficient * self.cfg_direction

    def get_actual_torque(self) -> int:
        """ 获取实际扭矩, 单位额定扭矩千分比 """
        return self.canopen_node.tpdo[1]['torque actual value'].raw

    def is_home_ok(self) -> bool:
        """ 回零成功 """
        is_status_word = self.canopen_node.tpdo[1]['status word'].raw
        logger.info(f"node id {self.cfg_nodeid}, status word {hex(is_status_word)}")
        return (is_status_word & 0x3400) == 0x1400

    def set_ip_mode_new_point(self, new_point: float) -> None:
        """ 设置插补模式新的位置点 """
        target_point = round(new_point * self.cfg_coefficient * self.cfg_direction)
        self.canopen_node.rpdo[2]['interpolation data record.1st setpoint'].raw = target_point
        self.canopen_node.rpdo[2].transmit()

    def set_pv_mode_new_velocity(self, new_velocity: float) -> None:
        """ 设置协议速度模式的新速度 """
        target_velocity = round(new_velocity * self.cfg_coefficient * self.cfg_direction)
        self.canopen_node.rpdo[2]['target velocity'].raw = target_velocity
        self.canopen_node.rpdo[2].transmit()

    def set_pp_mode_new_point_and_velocity(self, new_point: float, new_velocity: float) -> None:
        """ 设置协议位置模式的新位置和新巡航速度 """
        target_point = round(new_point * self.cfg_coefficient * self.cfg_direction)
        target_velocity = round(new_velocity * self.cfg_coefficient)

        self.canopen_node.rpdo[2]['target position'].raw = target_point
        self.canopen_node.rpdo[2]['profile velocity'].raw = target_velocity
        self.canopen_node.rpdo[2].transmit()
        self.canopen_node.controlword = State402.CW_OPERATION_ENABLED | 0x20    # does not block
        self.canopen_node.check_statusword()
        self.canopen_node.controlword = State402.CW_OPERATION_ENABLED | 0x30    # does not block

        self.reached_target_point = target_point

    def is_pp_mode_reached_target_point(self) -> bool:
        """ 确认协议位置模式目标是否到达 """
        return abs(self.canopen_node.tpdo[2]['position actual value'].raw - self.reached_target_point) <= 200

    def save_pp_mode_target_position(self, new_point: float):
        """ 设置目标位置 """
        self.target_position = new_point

    def save_pp_mode_target_velocity(self, new_velocity: float):
        """ 设置目标速差 """
        self.target_velocity = new_velocity

    def pp_mode_move(self):
        """ 使用协议位置模式移动到目标位置 """
        logger.info(f"node id {self.cfg_nodeid}, from {self.get_actual_position():.2f}mm to {self.target_position:.2f}mm.")
        self.set_pp_mode_new_point_and_velocity(self.target_position, self.target_velocity)

        while not self.is_pp_mode_reached_target_point():
            logger.info(f"node id {self.cfg_nodeid}, current position {self.get_actual_position():.2f}mm. current velocity {self.get_actual_velocity():.2f}mm/s.")
            self.set_pp_mode_new_point_and_velocity(self.target_position, self.target_velocity)
            time.sleep(0.2)

