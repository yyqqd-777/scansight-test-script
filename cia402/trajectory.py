#!/usr/bin/env python3

import math
from loguru import logger

class Trajectory():

    def __init__(self) -> None:
        pass

    def plan_trajectory(self, Xf: float, Xi: float, Vi: float,
                        Vmax: float, Amax: float, Dmax: float) -> None:
        """ 梯形轨迹生成 """
        """ // Symbol                     Description
            // Ta, Tv and Td              Duration of the stages of the AL profile
            // Xi and Vi                  Adapted initial conditions for the AL profile
            // Xf                         Position set-point
            // s                          Direction (sign) of the trajectory
            // Vmax, Amax, Dmax and jmax  Kinematic bounds
            // Ar, Dr and Vr              Reached values of acceleration and velocity
        """

        dX = Xf - Xi                            # 旅行距离
        stop_dist = (Vi * Vi) / (2.0 * Dmax)    # 最小停车距离
        dXstop = math.copysign(stop_dist, Vi)   # 最小停止位移
        s = math.copysign(1, dX - dXstop)       # 判断速度方向
        self.Ar_ = s * Amax                          # 最大加速度(有符号)
        self.Dr_ = -s * Dmax                         # 最大减速度(有符号)
        self.Vr_ = s * Vmax                          # 最大速度(有符号)

        # 如果我们以比巡航更快的速度开始, 那么我们需要减速而不是加速, 也就是论文中的 "双减速移动"
        if ((s * Vi) > (s * self.Vr_)):
            self.Ar_ = -s * Amax

        # 加速到巡航速度(Vr)和从巡航速度(Vr)减速到 0 的时间
        self.Ta_ = (self.Vr_ - Vi) / self.Ar_
        Td_ = -self.Vr_ / self.Dr_

        # 三角形规划和梯形规划的分界点, 最小梯形移动距离 
        dXmin = 0.5 * self.Ta_ * (self.Vr_ + Vi) + 0.5 * Td_ * self.Vr_

        # 判断轨迹形状
        if (s * dX < s * dXmin):
            # 短线移动(三角形轮廓)
            self.Vr_ = s * math.sqrt(max((self.Dr_ * Vi ** 2 + 2 * self.Ar_ * self.Dr_ * dX) / (self.Dr_ - self.Ar_), 0.0))
            self.Ta_ = max(0.0, (self.Vr_ - Vi) / self.Ar_)
            Td_ = max(0.0, -self.Vr_ / self.Dr_)
            self.Tv_ = 0.0
            logger.info("is triangle.")
        else:
            # 长线移动(梯形轮廓)
            self.Tv_ = (dX - dXmin) / self.Vr_
            logger.info("is trapezoid.")


        # 填写在求值时使用的其余值
        self.Tf_ = self.Ta_ + self.Tv_ + Td_
        self.Xi_ = Xi
        self.Xf_ = Xf
        self.Vi_ = Vi
        self.yAccel_ = Xi + Vi * self.Ta_ + 0.5 * self.Ar_ * self.Ta_ ** 2 # 加速阶段结束时的 Pos

        logger.info(f"Time spent {self.Tf_:.3f}s.")


    def eval_trajectory(self, t: float) -> dict:
        """ 获取时刻的梯形轨迹 """

        trajStep = {}
        if (t < 0.0) :                  # 初始条件
            trajStep['Y']   = self.Xi_
            trajStep['Yd']  = self.Vi_
            trajStep['Ydd'] = 0.0
        elif (t < self.Ta_) :                # 加速中
            trajStep['Y']   = self.Xi_ + self.Vi_ * t + 0.5 * self.Ar_ * t ** 2
            trajStep['Yd']  = self.Vi_ + self.Ar_ * t
            trajStep['Ydd'] = self.Ar_
        elif (t < self.Ta_ + self.Tv_) :          # 巡航中
            trajStep['Y']   = self.yAccel_ + self.Vr_ * ( t - self.Ta_)
            trajStep['Yd']  = self.Vr_
            trajStep['Ydd'] = 0.0
        elif (t < self.Tf_) :                # 减速中
            td              = t - self.Tf_
            trajStep['Y']   = self.Xf_ + 0.5 * self.Dr_ * td ** 2
            trajStep['Yd']  = self.Dr_ * td
            trajStep['Ydd'] = self.Dr_
        elif (t >= self.Tf_) :               # 最后的条件
            trajStep['Y']   = self.Xf_
            trajStep['Yd']  = 0.0
            trajStep['Ydd'] = 0.0
        else:
            """ TODO: report error here """

        return trajStep
