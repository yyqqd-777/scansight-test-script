#!/usr/bin/env python3

import time
from loguru import logger
from canopen.network import Network

from . import FlowServo
from . import Trajectory

class TwainSyncFlowServo():
    """ 心流伺服控制实例 """

    def __init__(self, network: Network, sync_time: float, config: dict, servo_config1: dict, servo_config2: dict):
        self.sync_time = sync_time
        self.cfg_name = config['name']
        self.cfg_max_acc = config['acc']
        self.cfg_max_dec = config['dec']
        self.cfg_cruising_speed = config['cruising speed']

        self.servo1 = FlowServo(network, sync_time, servo_config1)
        self.servo2 = FlowServo(network, sync_time, servo_config2)
        self.trajectory = Trajectory()

        self.trajectory_done_flag = False
        self.calc_flag = False
        self.new_position = 0

    def start_servo_sync_control(self) -> None:
        """ 启动双电机的同步控制 """
        self.calc_target_trajectory(0)
        self.servo1.register_pdo_callback(self.sync_move_callback)

    def calc_target_trajectory(self, target_position: float) -> None:
        """ 计算目标轨迹 """

        # 获取同步的实际位置和实际速度
        actual_sync_position = (self.servo1.get_actual_position() + self.servo2.get_actual_position()) * 0.5
        actual_sync_velocity = (self.servo1.get_actual_velocity() + self.servo2.get_actual_velocity()) * 0.5
        logger.info(f"{self.cfg_name} current position {actual_sync_position:.2f}, target position {target_position:.2f}.")
        self.trajectory.plan_trajectory(target_position, actual_sync_position, actual_sync_velocity, self.cfg_cruising_speed, self.cfg_max_acc, self.cfg_max_dec)
        self.execute_time = 0

    def sync_move_callback(self, _) -> None:
        """ 移动到目标位置, 非阻塞方式运行, 需定期执行从而完成必要的控制, 单位mm """

        if self.execute_time > self.trajectory.Tf_:
            self.pos_setpoint = self.trajectory.Xf_
            self.trajectory_done_flag = True
        else:
            traj_step = self.trajectory.eval_trajectory(self.execute_time)
            self.pos_setpoint = traj_step['Y']

        # logger.info(f"{self.cfg_name} set point {pos_setpoint_:.2f}")
        if abs(self.servo1.get_actual_position() - self.servo2.get_actual_position()) <= 25:
            self.servo1.set_ip_mode_new_point(self.pos_setpoint)
            self.servo2.set_ip_mode_new_point(self.pos_setpoint)
            self.execute_time += self.sync_time
        else:
            self.servo1.set_fault()
            self.servo2.set_fault()
            if self.servo1.is_fault() and self.servo2.is_fault():
                logger.error(f"{self.cfg_name} Two sides out of sync.")

        if self.calc_flag:
            self.trajectory_done_flag = False
            self.calc_target_trajectory(self.new_position)
            self.start_time_log = time.time()
            self.calc_flag = False

    def set_new_position(self, position_mm) -> None:
        """ 保存新的目标位置 """
        self.new_position = position_mm

    def sync_move_until_completed(self, position_mm) -> None:
        """ 移动机构, 直到移动完成 """
        if self.trajectory_done_flag:
            self.set_new_position(position_mm)
            self.calc_flag = True
            while self.calc_flag:
                time.sleep(0.1)
            while not self.trajectory_done_flag:
                logger.info(f"{self.cfg_name} set point {self.pos_setpoint:.2f}")
                time.sleep(0.1)
            logger.info(f"{self.cfg_name} move done, time spent {(time.time() - self.start_time_log):.3f}s.")
        else:
            logger.error(f"{self.cfg_name} command drop.")

