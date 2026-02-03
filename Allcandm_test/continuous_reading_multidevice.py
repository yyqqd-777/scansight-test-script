import canopen                     # 导入 canopen 库，用于 CANopen 协议通信
import time                        # 导入 time 模块，用于延时和时间相关操作
import argparse                    # 导入 argparse，用于解析命令行参数
import sys                         # 导入 sys，用于系统相关操作
import threading                   # 导入 threading，用于多线程
from loguru import logger          # 从 loguru 导入 logger，用于日志输出
from datetime import datetime      # 导入 datetime，用于获取当前时间
import concurrent.futures
import traceback

# 禁用shared_test中的标准日志，避免冲突
import logging
logging.getLogger('canopen').setLevel(logging.WARNING)
logging.getLogger('can').setLevel(logging.WARNING)

# 为每个设备创建独立的网络连接
device_networks = {}

def create_device_logger(node_id, log_filename):
    """为设备创建独立的logger"""
    device_logger = logger.bind(node_id=node_id)
    
    # 移除默认handler
    device_logger.remove()
    
    # 添加文件handler
    device_logger.add(
        log_filename,
        level="INFO",
        rotation="10 GB",
        retention="100 days",
        compression="zip",
        format="{time} - {level} - [Node {extra[node_id]}] - {message}"
    )
    
    # 添加控制台handler（简化格式）
    device_logger.add(
        sys.stdout,
        level="INFO",
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | Node {extra[node_id]: <2} | {message}"
    )
    
    return device_logger

def create_device_network(interface, node_id, logger):
    """为设备创建独立的网络连接"""
    try:
        # 每个设备有自己的网络对象
        network = canopen.Network()
        logger.info(f"尝试连接CAN接口: {interface}")
        network.connect(channel=interface, bustype="slcan")
        logger.info(f"CAN接口连接成功")
        return network
    except Exception as e:
        logger.error(f"创建网络连接失败: {e}")
        raise

def check_node_exists(network, node_id, eds_filename, logger, max_retries=3):
    """检查节点是否存在，带重试机制"""
    for retry in range(max_retries):
        try:
            logger.info(f"尝试连接节点 {node_id} (尝试 {retry+1}/{max_retries})")
            
            # 先发送复位命令
            network.send_message(0x000, [0x81, node_id])
            time.sleep(1)
            
            # 尝试添加节点
            node = network.add_node(node_id, eds_filename)
            
            # 尝试读取基本信息
            vendor_id = node.sdo[0x1018][1].raw
            logger.info(f"节点 {node_id} 响应，Vendor ID: 0x{vendor_id:x}")
            
            return node, True
        except Exception as e:
            logger.warning(f"连接节点 {node_id} 失败: {e}")
            time.sleep(1)
    
    return None, False

def run_single_device_test(node_id, udp_port, args, device_args, log_filename):
    """运行单个设备的测试"""
    device_logger = create_device_logger(node_id, log_filename)
    
    try:
        device_logger.info(f"开始设备 {node_id} 测试")
        device_logger.info(f"UDP端口: {udp_port}, IP: {device_args.get('target_ip', 'N/A')}")
        
        # 创建独立的网络连接
        network = create_device_network(args.interface, node_id, device_logger)
        
        # 尝试连接节点，增加重试次数
        max_retries = 5
        node = None
        
        for retry in range(max_retries):
            device_logger.info(f"尝试连接节点 {node_id} (第 {retry+1} 次)")
            try:
                # 在添加节点前稍微延迟，避免冲突
                time.sleep(retry * 0.5)
                
                # 添加节点
                node = network.add_node(node_id, args.eds_filename)
                
                # 尝试读取设备ID验证连接
                vendor_id = node.sdo[0x1018][1].raw
                device_logger.info(f"节点 {node_id} 连接成功，Vendor ID: 0x{vendor_id:x}")
                break
            except Exception as e:
                device_logger.warning(f"连接节点 {node_id} 失败: {e}")
                if retry < max_retries - 1:
                    time.sleep(2)
                else:
                    raise Exception(f"无法连接节点 {node_id}，已重试 {max_retries} 次")
        
        # 使用简化方式初始化AllcanDm，避免shared_test中的复杂逻辑
        from shared_test import AllcanDm
        
        # 创建设备参数字典
        device_args_dict = {
            'node_id': node_id,
            'eds_filename': args.eds_filename,
            'threshold': device_args.get('threshold', args.threshold),
            'led': device_args.get('led', args.led),
            'exposure': device_args.get('exposure', args.exposure),
            'dm_size_mm': device_args.get('dm_size_mm', args.dm_size_mm),
            'dm_size': device_args.get('dm_size', args.dm_size),
            'nominal_distance': device_args.get('nominal_distance', args.nominal_distance),
            'broadcast': device_args.get('broadcast', args.broadcast),
            'ignore_vl53': device_args.get('ignore_vl53', args.ignore_vl53),
            'operation_mode': device_args.get('operation_mode', args.operation_mode),
            'datamatrix_dense_offset': device_args.get('datamatrix_dense_offset', args.datamatrix_dense_offset),
            'decode_max_time_ms': device_args.get('decode_max_time_ms', args.decode_max_time_ms),
            'gain': device_args.get('gain', args.gain),
            'trans_type': device_args.get('trans_type', args.trans_type),
            'target_ip': device_args.get('target_ip', args.target_ip),
            'target_udp_port': udp_port
        }
        
        # 创建AllcanDm实例，使用bare_minimum模式
        device_logger.info(f"初始化ALLCAN-DM设备")
        dm = AllcanDm(network, device_args_dict, bare_minimum=True, force_reset=False)
        
        device_logger.info(
            f"ALLCAN DM设备信息 - 节点: {dm.node_id}, 版本: {dm.version}, 序列号: 0x{dm.serial_number:x}"
        )
        
        # 配置设备
        device_logger.info("配置设备参数")
        dm.config_dm(print_config=False)
        
        # 启动TPDO读取
        device_logger.info("启动TPDO读取")
        dm.start_tpdo_readings_no_callback()
        
        # 设置操作状态
        dm.node.nmt.state = "OPERATIONAL"
        
        # 开始测试循环
        count = 0
        valid_count = 0
        decode_time_list = []
        timeout_count = 0
        
        device_logger.info("开始连续扫码测试...")
        
        try:
            while True:
                try:
                    # 等待数据
                    dm.node.tpdo[4].wait_for_reception(timeout=5.0)
                    
                    # 读取数据
                    reading = {}
                    reading["status"] = dm.node.tpdo[1]["Sensor output.Status"].raw
                    reading["x_px"] = dm.node.tpdo[1]["Sensor output.Posx px"].raw
                    reading["y_px"] = dm.node.tpdo[1]["Sensor output.Posy px"].raw
                    reading["angle"] = dm.node.tpdo[1]["Sensor output.Angle fine"].raw / 100
                    reading["Capture Timestamp"] = dm.node.tpdo[3]["Sensor output.Capture Timestamp"].raw
                    reading["Computation Time ms"] = dm.node.tpdo[4]["Sensor output.Computation Time ms"].raw
                    reading["Decode complete timestamp"] = dm.node.tpdo[4]["Sensor output.Decode complete timestamp"].raw
                    
                    count += 1
                    decode_time = reading["Computation Time ms"]
                    
                    if decode_time > 15:
                        timeout_count += 1
                        device_logger.warning(f"扫码超时: {decode_time}ms")
                    
                    if reading["status"] == 0:
                        valid_count += 1
                        decode_time_list.append(decode_time)
                        
                        # 每10次成功扫码输出一次统计
                        if valid_count % 10 == 0:
                            avg_time = sum(decode_time_list[-10:]) / min(10, len(decode_time_list[-10:]))
                            device_logger.info(f"最近10次平均解码时间: {avg_time:.2f}ms")
                    
                    # 每50次扫码输出一次概要
                    if count % 50 == 0:
                        success_rate = valid_count / count * 100
                        device_logger.info(
                            f"进度 - 总次数: {count}, 成功: {valid_count}, "
                            f"成功率: {success_rate:.1f}%, 超时: {timeout_count}"
                        )
                    
                except KeyboardInterrupt:
                    device_logger.info("收到中断信号")
                    break
                except Exception as e:
                    device_logger.error(f"读取数据错误: {e}")
                    time.sleep(0.1)
                
        except KeyboardInterrupt:
            device_logger.info("测试被用户中断")
        finally:
            # 输出最终统计
            device_logger.info("=" * 60)
            device_logger.info("测试完成 - 最终统计:")
            device_logger.info(f"总扫码次数: {count}")
            device_logger.info(f"扫码成功次数: {valid_count}")
            
            if count > 0:
                device_logger.info(f"扫码成功率: {valid_count/count*100:.2f}%")
                device_logger.info(f"扫码超时率: {timeout_count/count*100:.2f}%")
            
            if decode_time_list:
                device_logger.info(f"平均解码时间: {sum(decode_time_list)/len(decode_time_list):.2f} ms")
                device_logger.info(f"最大解码时间: {max(decode_time_list):.2f} ms")
                device_logger.info(f"最小解码时间: {min(decode_time_list):.2f} ms")
            
            device_logger.info("=" * 60)
            
            # 清理资源
            try:
                network.disconnect()
                device_logger.info("网络连接已关闭")
            except:
                pass
        
        return f"节点 {node_id} 测试完成"
        
    except Exception as e:
        error_msg = f"设备 {node_id} 测试失败: {str(e)}"
        device_logger.error(error_msg)
        device_logger.error(traceback.format_exc())
        raise Exception(error_msg)

def main():
    parser = argparse.ArgumentParser(
        description="多设备 DataMatrix 连续扫码测试脚本 (改进版)"
    )
    
    # 基本参数
    parser.add_argument(
        "--interface", type=str, required=True, 
        default="/dev/cu.usbmodem112101", 
        help="CAN总线接口"
    )
    parser.add_argument(
        "--eds-filename", type=str, required=True, 
        default="ALLCAN-DATAMATRIX.eds",
        help="EDS文件路径"
    )
    
    # 设备参数
    parser.add_argument(
        "--node-ids",
        type=str,
        required=True,
        default="6,1,2,9",
        help="节点ID列表，用逗号分隔"
    )
    parser.add_argument(
        "--target-ips",
        type=str,
        required=True,
        default="10.0.64.152,10.0.64.153,10.0.64.154,10.0.64.155",
        help="目标IP地址列表，用逗号分隔"
    )
    parser.add_argument(
        "--target-udp-ports",
        type=str,
        required=True,
        default="5000,5001,5002,5003",
        help="目标UDP端口列表，用逗号分隔"
    )
    
    # 扫码参数
    parser.add_argument(
        "--threshold", type=int, default=2350,
        help="卷积阈值 (1900-2500)"
    )
    parser.add_argument(
        "--led", type=int, default=5,
        help="LED功率 (5-25)"
    )
    parser.add_argument(
        "--exposure", type=int, default=250,
        help="曝光时间 (微秒)"
    )
    parser.add_argument(
        "--dm-size-mm", type=int, default=230,
        help="DataMatrix尺寸 (mm)"
    )
    parser.add_argument(
        "--dm-size", type=int, default=12,
        help="DataMatrix单元数"
    )
    parser.add_argument(
        "--nominal_distance", type=int, default=70,
        help="标称距离 (mm)"
    )
    parser.add_argument(
        "--broadcast", type=int, default=1,
        help="广播图像"
    )
    parser.add_argument(
        "--ignore-vl53", type=int, default=1,
        help="忽略VL53传感器"
    )
    parser.add_argument(
        "--operation-mode", type=int, default=3,
        help="操作模式"
    )
    parser.add_argument(
        "--datamatrix-dense-offset", type=int, default=-10,
        help="密集模式垂直偏移"
    )
    parser.add_argument(
        "--decode-max-time-ms", type=int, default=10000,
        help="最大解码时间 (ms)"
    )
    parser.add_argument(
        "--gain", type=int, default=10,
        help="增益"
    )
    parser.add_argument(
        "--trans_type", type=int, default=3,
        help="传输类型"
    )
    
    args = parser.parse_args()
    
    # 解析设备列表
    node_ids = [int(nid.strip()) for nid in args.node_ids.split(",")]
    target_ips = [ip.strip() for ip in args.target_ips.split(",")]
    target_udp_ports = [int(port.strip()) for port in args.target_udp_ports.split(",")]
    
    print("=" * 60)
    print("多设备 DataMatrix 测试脚本 (改进版)")
    print("=" * 60)
    print(f"接口: {args.interface}")
    print(f"EDS文件: {args.eds_filename}")
    print(f"节点数量: {len(node_ids)}")
    print()
    
    for i, node_id in enumerate(node_ids):
        print(f"设备 {i+1}: 节点ID={node_id}, IP={target_ips[i]}, UDP端口={target_udp_ports[i]}")
    
    print()
    print("开始启动设备...")
    print()
    
    # 创建线程池，但限制同时运行的设备数量为1，避免CAN总线冲突
    # 或者使用顺序启动，而不是并发
    results = []
    
    try:
        # 顺序启动设备，避免CAN总线冲突
        for i, node_id in enumerate(node_ids):
            print(f"\n启动设备 {i+1}/{len(node_ids)}: 节点 {node_id}")
            print("-" * 40)
            
            # 创建日志文件名
            log_filename = f"dm_test_node_{node_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
            
            # 设备特定参数
            device_args = {
                'target_ip': target_ips[i],
                'threshold': args.threshold,
                'led': args.led,
                'exposure': args.exposure,
                'dm_size_mm': args.dm_size_mm,
                'dm_size': args.dm_size,
                'nominal_distance': args.nominal_distance,
                'broadcast': args.broadcast,
                'ignore_vl53': args.ignore_vl53,
                'operation_mode': args.operation_mode,
                'datamatrix_dense_offset': args.datamatrix_dense_offset,
                'decode_max_time_ms': args.decode_max_time_ms,
                'gain': args.gain,
                'trans_type': args.trans_type
            }
            
            try:
                # 在当前线程中运行设备测试
                result = run_single_device_test(
                    node_id, 
                    target_udp_ports[i], 
                    args, 
                    device_args, 
                    log_filename
                )
                results.append((node_id, result))
                print(f"设备 {node_id} 启动成功")
                
            except Exception as e:
                error_msg = str(e)
                results.append((node_id, f"失败: {error_msg}"))
                print(f"设备 {node_id} 启动失败: {error_msg}")
            
            # 设备间延迟，避免冲突
            if i < len(node_ids) - 1:
                print(f"等待5秒后启动下一个设备...")
                time.sleep(5)
    
    except KeyboardInterrupt:
        print("\n\n用户中断测试")
    finally:
        print("\n" + "=" * 60)
        print("测试结果汇总:")
        print("=" * 60)
        
        for node_id, status in results:
            print(f"节点 {node_id}: {status}")
        
        print("\n测试完成。")

if __name__ == "__main__":
    main()