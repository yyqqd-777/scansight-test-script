import canopen
import time
import zlib
import struct
import os
from loguru import logger
import sys
import math
from functools import partial
import numpy as np
import cv2
import configparser
import can
import threading


sys.path.append("..")
from cia402 import FlowServo

REV_MAJOR = 0
REV_MINOR = 1
REV_PATCH_MIN = 2
EDS_REVISION = 2


SYNC_TIME = 0.01
BITRATE = 1000000


# Servo configuration
servo_config = {
    "nodeid": 0x7E,
    "control mode": "PROFILED POSITION",
    "acceleration": 11000,
    "deceleration": 11000,
    "max velocity": 3750,
    "coefficient": 133.3333,
    "direction": 1,
    "home speed": 200,  # 300
    "home offset": 0,
    "home torque": 1000,
}


FIRMWARE_FILE_INDEX = 0x1F50
FIRMWARE_CONTROL_INDEX = 0x1F51

# Vendor and Product codes
EXPECTED_VENDOR_ID = 18499
EXPECTED_PRODUCT_CODE = 0x2495
EXPECTED_VERSION_CODE = 0x000100

# Firmware control values
SINGLE_BOOT = 0x1
CONFIRMED = 0x80
RESET_STATE = "RESET"


def extract_file_revision(file_path):
    # Create a ConfigParser instance
    config = configparser.ConfigParser(allow_no_value=True)

    # Read the EDS file
    config.read(file_path)

    # Extract the FileRevision as an integer
    try:
        file_revision = int(config.get("FileInfo", "FileRevision"))
        return file_revision
    except (configparser.NoOptionError, configparser.NoSectionError, ValueError) as e:
        return None


def read_pgm_file(filename):
    """
    Reads a PGM file and returns the image data as a list of integers.
    Supports both binary (P5) and ASCII (P2) formats.
    """
    with open(filename, "rb") as f:
        # Read magic number (P2 or P5)
        magic_number = f.readline().strip()
        if magic_number == b"P5":
            # Binary format
            binary = True
        elif magic_number == b"P2":
            # ASCII format
            binary = False
        else:
            raise ValueError("Unsupported PGM format or invalid magic number.")

        # Read header information
        width = height = maxval = None
        while True:
            line = f.readline()
            if not line:
                break  # EOF
            line = line.strip()
            if line.startswith(b"#"):
                continue  # Skip comments
            if not width or not height:
                # Read width and height
                dimensions = line.split()
                if len(dimensions) >= 2:
                    width, height = int(dimensions[0]), int(dimensions[1])
                else:
                    # Read the next line if dimensions are split across lines
                    line = f.readline().strip()
                    dimensions += line.split()
                    width, height = int(dimensions[0]), int(dimensions[1])
            elif not maxval:
                # Read maximum gray value
                maxval = int(line)
                break  # Header read complete

        if maxval > 255:
            raise ValueError("Only 8-bit PGM files are supported.")

        # Read image data
        num_pixels = width * height
        if binary:
            # Binary format
            image_data = f.read(num_pixels)
            if len(image_data) != num_pixels:
                raise ValueError("Image data is incomplete.")
            pixels = list(image_data)
        else:
            # ASCII format
            pixel_values = []
            while len(pixel_values) < num_pixels:
                line = f.readline()
                if not line:
                    break
                line = line.strip()
                if line.startswith(b"#") or not line:
                    continue
                pixel_values.extend(line.split())
            if len(pixel_values) != num_pixels:
                raise ValueError("Image data is incomplete.")
            pixels = [int(p) for p in pixel_values]

        return pixels


def calculate_brightness(pixels):
    """
    Calculates the average brightness of the image.
    """
    return sum(pixels) / len(pixels)


def linear_regression(x_values, y_values):
    """
    Performs linear regression on the provided data and returns the slope, intercept, and R-squared value.

    Parameters:
    x_values (list): Independent variable data (e.g., PWM values).
    y_values (list): Dependent variable data (e.g., brightness values).

    Returns:
    a (float): Slope of the fitted line.
    b (float): Intercept of the fitted line.
    R_squared (float): Coefficient of determination indicating the goodness of fit.
    """
    n = len(x_values)
    if n != len(y_values):
        raise ValueError("The length of x_values and y_values must be equal.")

    # Calculate means
    mean_x = sum(x_values) / n
    mean_y = sum(y_values) / n

    # Calculate the numerator and denominator for the slope (a)
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(x_values, y_values))
    denominator = sum((x - mean_x) ** 2 for x in x_values)
    if denominator == 0:
        raise ValueError("Denominator for slope calculation is zero.")

    a = numerator / denominator
    b = mean_y - a * mean_x

    # Calculate R-squared
    total_variance = sum((y - mean_y) ** 2 for y in y_values)
    residuals = [y - (a * x + b) for x, y in zip(x_values, y_values)]
    residual_sum_of_squares = sum(res**2 for res in residuals)
    R_squared = (
        1 - residual_sum_of_squares / total_variance if total_variance != 0 else 0
    )

    return a, b, R_squared


def uint64_to_string(value, byteorder="big", encoding="ascii"):
    byte_sequence = value.to_bytes(8, byteorder=byteorder)
    string_value = byte_sequence.decode(encoding, errors="ignore").strip("\x00")
    return string_value


class Rail:
    def __init__(self, network):
        self.frame_servo = FlowServo(
            network, SYNC_TIME, servo_config, eds="./cia402/flowservo.eds"
        )
        self.frame_servo.canopen_init()
        self.frame_servo.canopen_node.sdo["digital input control"][
            "special function enable"
        ].raw = 0x07
        network.sync.start(SYNC_TIME)
        self.frame_servo.init_402()
        self.servo_config = servo_config

    def check_rail_position(self, value):
        """Validate rail position argument."""
        try:
            i_value = int(value)
        except ValueError:
            raise ValueError(f"rail_position must be an integer. Received '{value}'.")
        if i_value < 0 or i_value > 2000:
            raise ValueError(
                f"rail_position must be between 0 and 2000. Received {i_value}."
            )
        return i_value

    def is_fault(self) -> bool:
        return self.frame_servo.is_fault()

    def frame_reset(self) -> bool:
        logger.info("Frame reset thread start.")
        self.frame_servo.home_reset_of_home_switch_21()
        logger.info("Frame reset thread finish.")
        self.frame_servo.enable()
        return not self.is_fault()

    def frame_move(self, position_mm) -> bool:
        logger.trace("Frame move thread start.")
        if position_mm < 0:
            position_mm = 0
        if position_mm > 2000:
            position_mm = 2000
        self.frame_servo.save_pp_mode_target_position(position_mm)
        self.frame_servo.pp_mode_move()
        logger.trace("Frame move thread finish.")
        return True


def check_eds_filename(eds_filename):
    if not os.path.isfile(eds_filename):
        logger.error(f"EDS file '{eds_filename}' does not exist.")
        raise FileNotFoundError(f"EDS file '{eds_filename}' not found.")

    file_revision = extract_file_revision(eds_filename)

    if file_revision is None:
        raise RuntimeError(
            f"Could not parse File Revision on EDS file '{eds_filename}'."
        )

    if file_revision != EDS_REVISION:
        raise RuntimeError(
            f"Wrong File Revision on EDS file '{file_revision}'.  Must be {EDS_REVISION}"
        )

    logger.info(f"EDS FileRevision: {file_revision}")


def send_reset_node(network: canopen.Network, node_id):
    network.send_message(0x000, [0x81, node_id])


def check_if_node_exists(network: canopen.Network, node_id, eds_filename):
    node = network.add_node(node_id, eds_filename)
    network.send_message(0x000, [0x81, node_id])
    t0 = time.time()
    node.nmt.wait_for_bootup(10)
    del network.nodes[node_id]
    return time.time() - t0 < 9


class AllcanDm:
    def __init__(
        self, network: canopen.Network, args, force_reset=True, bare_minimum=False
    ):

        self.network = network
        self.args = args
        self.bare_minimum = bare_minimum

        if type(args) is dict:
            self.node_id = args["node_id"]
            self.eds_filename = args["eds_filename"]
        else:
            self.node_id = args.node_id
            self.eds_filename = args.eds_filename

        logger.trace(
            f"Creating dm using node id {self.node_id} and eds {self.eds_filename}"
        )

        self.node = self.network.add_node(self.node_id, self.eds_filename)
        if not self.node_is_up():
            logger.exception(f"Node {self.node_id} is not answering")
            raise RuntimeError(f"Node {self.node_id} is not answering")

        if not self.is_allcan_dm():
            raise f"Node {self.node_id} is not an ALLCAN-DM"

        if not self.bare_minimum:
            self.config_dm()

        if force_reset:
            self.reset()
        self.id = self.get_id()
        self.version_code = self.id["version_code"]
        self.major = (self.version_code >> 16) & 0xFF
        self.minor = (self.version_code >> 8) & 0xFF
        self.patch = self.version_code & 0xFF
        self.version = f"0x{self.version_code:06x} ({self.major:02}.{self.minor:02}.{self.patch:02})"
        self.serial_number = self.id["serial_number"]
        logger.info(
            f"ALLCAN  DM at node {self.node_id} version: {self.version}  S/N: 0x{self.serial_number:x}"
        )
        # if (
        #     REV_MAJOR != self.major
        #     or REV_MINOR != self.minor
        #     or REV_PATCH_MIN > self.patch
        # ):
        #     current_version = f"{self.major}.{self.minor}.{self.patch}"
        #     required_version = f"{REV_MAJOR}.{REV_MINOR}.{REV_PATCH_MIN}"
        #     message = (
        #         f"Incompatible ALLCAN-DM version detected (version_code={self.version_code:08x}). "
        #         f"Current ALLCAN-DM version: {current_version}. "
        #         f"Required ALLCAN-DM version: {required_version} (patch level at least {REV_PATCH_MIN})."
        #     )
        #     logger.error(message)
        #     raise ValueError(message)

    def reset(self):
        self.node.nmt.state = "RESET"
        t0 = time.time()
        try:
            self.node.nmt.wait_for_bootup(10)
            time.sleep(3)
            if not self.bare_minimum:
                if not type(self.args) is dict:
                    self.config_dm()
                    time.sleep(3)
        except:
            return False
        try:
            vendor_id = self.node.sdo[0x1018][1].raw
            time.sleep(1)
        except:
            return False
        return True

    def change_node_id(self, new_node_id, save=False):
        old_node_id = self.node_id

        node_data = self.get_id()
        success = self.network.lss.send_switch_state_selective(
            node_data["vendor_id"],
            node_data["product_code"],
            node_data["version_code"],
            node_data["serial_number"],
        )
        if not success:
            raise "Failed to select node via LSS"

        old_node_id = self.network.lss.inquire_node_id()
        self.network.lss.configure_node_id(new_node_id)
        logger.info(f"Changed node ID from {old_node_id} to {new_node_id}")
        time.sleep(0.2)

        if save:
            logger.trace("Saving node ID change")
            self.network.lss.store_configuration()
            time.sleep(0.5)

        self.network.lss.send_switch_state_global(self.network.lss.WAITING_STATE)
        time.sleep(0.2)
        # Reset communication on the old node ID
        logger.info(f"ALLCAN-DM at node id {self.node_id} Reset communication")
        self.node.nmt.state = "RESET COMMUNICATION"
        time.sleep(6)
        # Add new node_id
        logger.trace(f"Remove old node_id={self.node_id}")
        del self.network.nodes[self.node_id]
        logger.trace(f"Add new node_id={new_node_id}")
        self.node_id = new_node_id
        self.node = self.network.add_node(self.node_id, self.eds_filename)
        logger.trace(f"check if new_node_id={self.node_id} it is allcan_dm")
        if not self.is_allcan_dm():
            raise f"Node {self.node_id} is not an ALLCAN-DM"
        if save:
            logger.info(
                f"ALLCAN-DM changed from node {old_node_id} to node {self.node_id} - it will keepp at {self.node_id} after reset"
            )
        else:
            logger.info(
                f"ALLCAN-DM changed from node {old_node_id} to node {self.node_id} - it will revert to {old_node_id} after reset"
            )

    def node_is_up(self):
        logger.trace(f"Checking if {self.node_id}  is up")
        try:
            self.node.sdo[0x1018][1].raw
        except:
            return False
        return True

    def get_crc32_checksum(self, data):
        return zlib.crc32(data) & 0xFFFFFFFF

    def prepare_firmware_package(self, filename):
        with open(filename, "rb") as f:
            firmware_data = f.read()
        packed_size = struct.pack("<I", len(firmware_data))
        packed_crc32 = struct.pack("<I", self.get_crc32_checksum(firmware_data))
        return packed_size + packed_crc32 + firmware_data

    def send_firmware(self, filename):
        firmware_data = self.prepare_firmware_package(filename)
        with self.node.sdo[FIRMWARE_FILE_INDEX][1].open(
            "wb", size=len(firmware_data), block_transfer=False
        ) as outfile:
            outfile.write(firmware_data)

    def ota(self, filename, mode):
        # print(f"Using node_id={node_id}")
        vendor_id = self.node.sdo[0x1018][1].raw
        product_code = self.node.sdo[0x1018][2].raw
        version_code = self.node.sdo[0x1018][3].raw
        # print(f"Vendor ID: 0x{vendor_id:x}, Product Code: 0x{product_code:x} Version code: 0x{version_code:x}")

        # if vendor_id != EXPECTED_VENDOR_ID or product_code != EXPECTED_PRODUCT_CODE or version_code!=EXPECTED_VERSION_CODE:
        #    raise ValueError(f"Unexpected vendor ID (0x{vendor_id:x}) or product code (0x{product_code:x} or version code (0x{version_code:x}) - expected 0x{EXPECTED_VENDOR_ID:x}/0x{EXPECTED_PRODUCT_CODE:x}/0x{EXPECTED_VERSION_CODE:x}")

        start_time = time.time()
        self.send_firmware(filename)
        elapsed_time = time.time() - start_time
        file_size = os.path.getsize(filename)
        print(f"File sent - {file_size} bytes, {file_size // elapsed_time} bytes/s")

        firmware_control_value = SINGLE_BOOT if mode == "single" else CONFIRMED
        self.node.sdo[FIRMWARE_CONTROL_INDEX][1].raw = firmware_control_value
        print(f"Restarting with new firmware as {mode} boot")
        self.reset()
        # self.node.nmt.state = RESET_STATE
        # time.sleep(10)

    def read_pgm_image(self, filename, already_requested, use_block_transfer):
        if not already_requested:
            self.node.sdo["Get Image"]["Save in buffer"].raw = 0  ## read immediately
        image_size_bytes = 0
        t0 = time.time()
        while image_size_bytes == 0:
            time.sleep(0.1)
            image_size_bytes = self.node.sdo["Get Image"]["Image size bytes"].raw
            if time.time() - t0 > 5:
                raise RuntimeError("Timeout while waiting for the image")

        image_w = self.node.sdo["Get Image"]["Image Width"].raw
        image_h = self.node.sdo["Get Image"]["Image Height"].raw

        num_pixels = image_w * image_h

        logger.info(
            f"ALLCAN DM nod_id {self.node_id} Image requested (PGM) - {image_size_bytes} bytes, {image_w} W x {image_h} H , block transfer? {use_block_transfer}"
        )
        t0 = time.time()
        with self.node.sdo["Get Image"]["Image Data"].open(
            "rb", block_transfer=use_block_transfer
        ) as infile:
            image_data = infile.read()
        t1 = time.time()

        dt = t1 - t0
        logger.info(
            f"ALLCAN DM nod_id {self.node_id} Total time = {dt:.2f}s, Data rate = {image_size_bytes / dt:.2f} bytes/s"
        )

        # Save the PGM file
        with open(filename, "wb") as pgm_file:
            # Write the PGM header
            pgm_file.write(b"P5\n")  # PGM format
            pgm_file.write(f"{image_w} {image_h}\n".encode())  # Width and height
            pgm_file.write(b"255\n")  # Maximum pixel value
            # Write the image data
            pgm_file.write(image_data)

        image_array = np.frombuffer(image_data, dtype=np.uint8).reshape(
            (image_h, image_w)
        )
        cv2.imwrite(filename.replace(".pgm", ".png"), image_array)

    def is_allcan_dm(self):
        vendor_id = self.node.sdo[0x1018][1].raw
        product_code = self.node.sdo[0x1018][2].raw
        return product_code == 0x2495 and vendor_id == 0x4843

    def get_id(self):
        vendor_id = self.node.sdo[0x1018][1].raw
        product_code = self.node.sdo[0x1018][2].raw
        version_code = self.node.sdo[0x1018][3].raw
        serial_number = self.node.sdo[0x1018][4].raw
        is_allcan_dm = self.is_allcan_dm()
        return {
            "is_allcan_dm": is_allcan_dm,
            "vendor_id": vendor_id,
            "product_code": product_code,
            "version_code": version_code,
            "serial_number": serial_number,
        }

    def print_dm_id(self):
        vendor_id = self.node.sdo[0x1018][1].raw
        product_code = self.node.sdo[0x1018][2].raw
        version_code = self.node.sdo[0x1018][3].raw
        serial_number = self.node.sdo[0x1018][4].raw
        is_allcan_dm = self.is_allcan_dm()

        if is_allcan_dm:
            major = (version_code >> 16) & 0xFF
            minor = (version_code >> 8) & 0xFF
            patch = version_code & 0xFF

            print(f"ALLCAN-DM:")
            print(f"Vendor ID: 0x{vendor_id:x}")
            print(f"Product Code: 0x{product_code:x}")
            print(
                f"Version Code: 0x{version_code:06x} ({major:02}.{minor:02}.{patch:02})"
            )
            print(f"Serial Number: 0x{serial_number:x}")
        else:
            print(f"It is **NOT** ALLCAN-DM:")
            if vendor_id != 0x4843:
                print(
                    f"Vendor ID does not match - it is not an HC product (found 0x{vendor_id:x})"
                )
            if product_code != 0x2495:
                print(
                    f"Product Code does not match: found 0x{product_code:x}, expected 0x2495 (P2495)"
                )

        return {
            "is_allcan_dm": is_allcan_dm,
            "vendor_id": vendor_id,
            "product_code": product_code,
            "version_code": version_code,
            "serial_number": serial_number,
        }

    def set_led(self, led):
        self.node.sdo["Sensor configuration"]["LED power control"].raw = led

    def get_led(self):
        return self.node.sdo["Sensor configuration"]["LED power control"].raw

    def get_config_dm(self):
        ret = {}
        sensor_config = self.node.sdo["Sensor configuration"]
        ret["dm_size"] = sensor_config["Datamatrix type"].raw
        ret["dm_size_mm"] = sensor_config["Datamatrix size mmx10"].raw
        ret["threshold"] = sensor_config["Convolution threshold"].raw
        ret["exposure"] = sensor_config["Exposure"].raw
        ret["nominal_distance_mm"] = sensor_config["Nominal distance mm"].raw
        ret["led"] = sensor_config["LED power control"].raw
        ret["ignore_vl53"] = sensor_config["Ignore VL53"].raw
        ret["operation_mode"] = sensor_config["Operation Mode"].raw
        ret["datamatrix_dense_offset"] = sensor_config["Dense Mode Vertical Offset"].raw
        ret["broadcast"] = self.node.sdo["TCPIP"]["broadcast image"].raw

        return ret

    def ip_to_hex(self, data):
        return bytes(int(part) for part in reversed(data.split('.')))

    def config_dm(self, print_config=True):
        eds_filename = self.args.eds_filename
        if hasattr(self.args, "threshold"):
            threshold = self.args.threshold
        else:
            threshold = 2350
        if hasattr(self.args, "led"):
            led = self.args.led
        else:
            led = 10

        if hasattr(self.args, "exposure"):
            exposure = self.args.exposure
        else:
            exposure = 300

        if hasattr(self.args, "dm_size_mm"):
            dm_size_mm = self.args.dm_size_mm
        else:
            dm_size_mm = 23

        if hasattr(self.args, "dm_size"):
            dm_size = self.args.dm_size
        else:
            dm_size = 16

        if hasattr(self.args, "nominal_distance"):
            nominal_distance_mm = self.args.nominal_distance
        else:
            nominal_distance_mm = 100

        if hasattr(self.args, "broadcast"):
            broadcast = self.args.broadcast
        else:
            broadcast = 0

        if hasattr(self.args, "ignore_vl53"):
            ignore_vl53 = self.args.ignore_vl53
        else:
            ignore_vl53 = 0

        if hasattr(self.args, "operation_mode"):
            operation_mode = self.args.operation_mode
        else:
            operation_mode = 0

        if hasattr(self.args, "datamatrix_dense_offset"):
            datamatrix_dense_offset = self.args.datamatrix_dense_offset
        else:
            datamatrix_dense_offset = 0

        if hasattr(self.args, "decode_max_time_ms"):
            decode_max_time_ms = self.args.decode_max_time_ms
        else:
            decode_max_time_ms = 10

        if hasattr(self.args, "gain"):
            gain = self.args.gain
        else:
            gain = 1

        if hasattr(self.args, "barrier"):
            barrier = self.args.barrier
        else:
            barrier = 40

        if hasattr(self.args, "step"):
            step = self.args.step
        else:
            step = 1

        if hasattr(self.args, "epsilon"):
            epsilon = self.args.epsilon
        else:
            epsilon = 25

        if hasattr(self.args, "minpoints"):
            minpoints = self.args.minpoints
        else:
            minpoints = 2

        if hasattr(self.args, "trans_type"):
            trans_type = self.args.trans_type
        else:
            trans_type = 1

        if hasattr(self.args, "target_ip"):
            target_ip = self.args.target_ip

        if hasattr(self.args, "source_ip"):
            source_ip = self.args.source_ip

        if hasattr(self.args, "target_udp_port"):
            target_udp_port = self.args.target_udp_port

        if print_config:
            print("Arguments:")
            print(f"\tConvolution Threshold: {threshold}")
            print(f"\tLED: {led}")
            print(f"\tDatamatrix size: {dm_size_mm} mm")
            print(f"\tDatamatrix type (# cells): {dm_size}x{dm_size}")
            print(f"\tExposure: {exposure} us")
            print(f"\tNominal distance: {nominal_distance_mm} mm")
            print(f"\tImage Broadcast: {broadcast}")
            print(f"\tIgnore VL53: {ignore_vl53}")
            print(f"\tMode of Operation: {operation_mode}")
            print(f"\ty-offset (Dense mode): {datamatrix_dense_offset}")
            print(f"\tDecode Max time: {decode_max_time_ms} ms")
            print(f"\tGain: {gain}")
            print(f"\tBarrier: {barrier} mm")
            print(f"\tStep: {step} mm")
            print(f"\tEpsilon: {epsilon} mm")
            print(f"\tMin Points: {minpoints}")
            print(f"\tTransmission type: {trans_type} (0=CANOPEN, 1=TCP/IP)")
            print(f"\tTarget IP: {target_ip}")
            print(f"\tSource IP: {source_ip}")
            print(f"\tTarget UDP Port: {target_udp_port}")



        try:
            self.node.sdo["TCPIP"]["broadcast image"].raw = broadcast
            self.node.sdo["TCPIP"]["Target IP"].raw = self.ip_to_hex(target_ip)
            self.node.sdo["TCPIP"]["Source IP"].raw = self.ip_to_hex(source_ip)
            self.node.sdo["TCPIP"]["Target UDP Port"].raw = target_udp_port
            self.node.sdo["Transmission Type"].raw = trans_type
            sensor_config = self.node.sdo["Sensor configuration"]
            sensor_config["Datamatrix type"].raw = dm_size
            sensor_config["Datamatrix size mmx10"].raw = dm_size_mm
            sensor_config["Convolution threshold"].raw = threshold
            sensor_config["Exposure"].raw = exposure
            sensor_config["Nominal distance mm"].raw = nominal_distance_mm
            sensor_config["LED power control"].raw = led
            sensor_config["Ignore VL53"].raw = ignore_vl53
            sensor_config["Ignore VL53"].raw = ignore_vl53
            sensor_config["Operation Mode"].raw = operation_mode
            sensor_config["Dense Mode Vertical Offset"].raw = datamatrix_dense_offset
            sensor_config["Decode Max time"].raw = decode_max_time_ms
            sensor_config["Gain"].raw = gain
            sensor_config["FastBarrier"].raw = barrier
            sensor_config["FastStep"].raw = step
            sensor_config["DBSCAN Epsilon"].raw = epsilon
            sensor_config["DBSCAN Minpoints"].raw = minpoints
        except Exception as e:
            logger.error(f"Failed to set sensor configuration: {e}")

        time.sleep(1)

        current_state = self.node.nmt.state
        self.node.nmt.state = "PRE-OPERATIONAL"
        self.node.tpdo.read()

        for i in range(1, 5):
            self.node.tpdo[i].clear()
            self.node.tpdo[i].enabled = False

        self.node.tpdo.save()
        time.sleep(0.1)

        self.node.nmt.state = current_state
        # 保存配置
        self.node.sdo[0x1010][0x01].raw = 0x65766173

    def get_dm_reading_sdo(self):
        ret = {}
        ret["x_px"] = self.node.sdo["Sensor output"]["Posx px"].raw
        ret["y_px"] = self.node.sdo["Sensor output"]["Posy px"].raw
        ret["x_mm"] = self.node.sdo["Sensor output"]["Posx mm x10"].raw / 10
        ret["y_mm"] = self.node.sdo["Sensor output"]["Posy mm x10"].raw / 10
        ret["angle"] = self.node.sdo["Sensor output"]["Angle fine"].raw / 100
        ret["label"] = self.node.sdo["Sensor output"]["Encoded string"].raw
        ret["distance"] = self.node.sdo["Sensor output"]["Distance mm"].raw
        ret["status"] = self.node.sdo["Sensor output"]["Status"].raw

        return ret

    def start_tpdo_readings_no_callback(self):
        self.next_data = None
        self.tpdo_next_state = None
        self.data = []

        original_state = self.node.nmt.state
        self.node.nmt.state = "PRE-OPERATIONAL"
        time.sleep(0.1)

        self.node.tpdo.read()
        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].clear()

        # TPDO1
        self.node.tpdo[1].add_variable("Sensor output", "Status")
        self.node.tpdo[1].add_variable("Sensor output", "Posx px")
        self.node.tpdo[1].add_variable("Sensor output", "Posy px")
        self.node.tpdo[1].add_variable("Sensor output", "Angle fine")

        # TPDO2：字符串前 8 字节
        self.node.tpdo[2].add_variable("Sensor output", "Encoded string 0-7")

        # TPDO3：Capture Timestamp
        self.node.tpdo[3].add_variable("Sensor output", "Capture Timestamp")

        # TPDO4：解码时间
        self.node.tpdo[4].add_variable("Sensor output", "Computation Time ms")
        self.node.tpdo[4].add_variable("Sensor output", "Age ms")
        self.node.tpdo[4].add_variable("Sensor output", "Decode complete timestamp")

        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].trans_type = 0xFE
            self.node.tpdo[tpdo_num].enabled = True

        self.node.tpdo.save()
        self.node.nmt.state = original_state

    def add_tpdo_callback(self, tpdo_num, callback):
        self.node.tpdo[tpdo_num].add_callback(partial(callback))

    def start_tpdo_reading_for_corner_test(self):
        self.next_data = None
        self.tpdo_next_state = None
        self.data = []

        original_state = self.node.nmt.state
        self.node.nmt.state = "PRE-OPERATIONAL"
        time.sleep(0.1)
        self.node.tpdo.read()
        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].clear()

        self.node.tpdo[1].add_variable("Sensor output", "Status")  # 1 bytes
        self.node.tpdo[1].add_variable("Sensor output", "Posx px")  # 2 bytes
        self.node.tpdo[1].add_variable("Sensor output", "Posy px")  # 2 bytes
        self.node.tpdo[1].add_variable("Sensor output", "Angle fine")  # 2 bytes

        self.node.tpdo[2].add_variable("Sensor output", "FAST Point Count")
        self.node.tpdo[2].add_variable("Sensor output", "NMS Point Count")
        # self.node.tpdo[3].add_variable("Sensor output", "Encoded string 8-15")
        self.node.tpdo[3].add_variable("Sensor output", "Capture Timestamp")  
        # self.node.tpdo[4].add_variable("Sensor output", "Posx mm x10")  # 2 bytes
        # self.node.tpdo[4].add_variable("Sensor output", "Posy mm x10")  # 2 bytes
        # self.node.tpdo[4].add_variable("Sensor output", "Distance mm")  # 2 bytes
        # self.node.tpdo[4].add_variable("Sensor output", "Age ms")  # 1 bytes
        self.node.tpdo[4].add_variable("Sensor output", "Computation Time ms") 
        self.node.tpdo[4].add_variable("Sensor output", "Age ms")
        self.node.tpdo[4].add_variable("Sensor output", "Decode complete timestamp") # 4 bytes

        

        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].trans_type = 0xFF
            self.node.tpdo[tpdo_num].enabled = True

        # Save new configuration (node must be in pre-operational)
        self.node.tpdo.save()
        self.node.nmt.state = original_state

    def start_tpdo_readings(self, rail: Rail, type=1):
        self.rail = rail
        self.next_data = None
        self.tpdo_next_state = None
        self.data = []

        original_state = self.node.nmt.state
        self.node.nmt.state = "PRE-OPERATIONAL"
        time.sleep(0.1)

        self.node.tpdo.read()
        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].clear()

        # TPDO1
        self.node.tpdo[1].add_variable("Sensor output", "Status")
        self.node.tpdo[1].add_variable("Sensor output", "Posx mm x10")
        self.node.tpdo[1].add_variable("Sensor output", "Posy mm x10")
        self.node.tpdo[1].add_variable("Sensor output", "Angle fine")

        # TPDO2
        self.node.tpdo[2].add_variable("Sensor output", "Encoded string 0-7")

        # TPDO3：Capture Timestamp
        self.node.tpdo[3].add_variable("Sensor output", "Capture Timestamp")

        # TPDO4
        self.node.tpdo[4].add_variable("Sensor output", "Computation Time ms")
        self.node.tpdo[4].add_variable("Sensor output", "Age ms")
        self.node.tpdo[4].add_variable("Sensor output", "Decode complete timestamp")

        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].trans_type = type
            self.node.tpdo[tpdo_num].enabled = True

        self.node.tpdo.save()

        # callbacks
        self.node.tpdo[1].add_callback(partial(self.read_dm_tpdo_1))
        self.node.tpdo[2].add_callback(partial(self.read_dm_tpdo_2))
        self.node.tpdo[3].add_callback(partial(self.read_dm_tpdo_3))
        self.node.tpdo[4].add_callback(partial(self.read_dm_tpdo_4))

        self.node.nmt.state = original_state


    def end_tpdo_readings(self):
        original_state = self.node.nmt.state
        self.node.nmt.state = "PRE-OPERATIONAL"
        time.sleep(0.1)
        self.node.tpdo.read()
        for tpdo_num in range(1, 5):
            self.node.tpdo[tpdo_num].clear()
            self.node.tpdo[tpdo_num].enabled = False

        # Save new configuration (node must be in pre-operational)
        self.node.tpdo.save()
        self.node.nmt.state = original_state
        self.rail = None
        self.next_data = None
        self.tpdo_next_state = None
        self.data = []

    def read_dm_tpdo_1(self, message):
        self.next_data = None
        self.next_data = {}
        pa = self.rail.frame_servo.get_actual_position()
        va = self.rail.frame_servo.get_actual_velocity()
        ta = self.node.tpdo[1].timestamp
        if self.rail.frame_servo.get_actual_position() != pa:
            pa = self.rail.frame_servo.get_actual_position()
            va = self.rail.frame_servo.get_actual_velocity()
            ta = self.node.tpdo[1].timestamp

        self.next_data["t0"] = ta
        pos = pa
        vel = va

        self.next_data["pos_rail"] = pos
        self.next_data["vel_rail"] = vel
        self.next_data["x_mm"] = message["Sensor output.Posx mm x10"].raw / 10
        self.next_data["y_mm"] = message["Sensor output.Posy mm x10"].raw / 10

        status = message["Sensor output.Status"].raw
        angle_fine = message["Sensor output.Angle fine"].raw / 100.0

        self.next_data["angle"] = angle_fine
        self.next_data["status"] = status

        self.tpdo_next_state = 2

    def read_dm_tpdo_2(self, message):
        if self.tpdo_next_state != 2:
            self.tpdo_next_state = 0
            self.next_data = None
            return

        code = message["Sensor output.Encoded string 0-7"].raw
        code_bytes = struct.pack(
            "<Q", code
        )  # '<Q' means little-endian 64-bit unsigned integer
        code_str = code_bytes.decode("utf-8").rstrip("\x00")  # Strip null terminators
        code_str = code_str.split("\x00")[0]
        self.next_data["string_0_7"] = code_str

        self.tpdo_next_state = 3

    # def read_dm_tpdo_3(self, message):
    #     if self.tpdo_next_state != 3:
    #         self.tpdo_next_state = 0
    #         self.next_data = None
    #         return

    #     code = message["Sensor output.Encoded string 8-15"].raw
    #     code_bytes = struct.pack(
    #         "<Q", code
    #     )  # '<Q' means little-endian 64-bit unsigned integer
    #     code_str = code_bytes.decode("utf-8").rstrip("\x00")  # Strip null terminators
    #     code_str = code_str.split("\x00")[0]
    #     self.next_data["string_8_15"] = code_str
    #     self.next_data["label"] = (
    #         f'{self.next_data["string_0_7"]}{self.next_data["string_8_15"]}'
    #     )

    #     self.tpdo_next_state = 4

    def read_dm_tpdo_3(self, message):
        if self.tpdo_next_state != 3:
            self._reset_state()
            return

        self.next_data["can_time_capture_time_us"] = message[
            "Sensor output.Capture Timestamp"
        ].raw

        self.tpdo_next_state = 4

    def read_dm_tpdo_4(self, message):
        if self.tpdo_next_state != 4:
            self.tpdo_next_state = 0
            self.next_data = None
            return
        self.next_data["tf"] = time.time()
        self.next_data["can_time_capture_time_us"] = message[
            "Sensor output.Capture Timestamp"
        ].raw
        self.data.append(self.next_data)
        self.tpdo_next_state = 0
        self.next_data = None

    # def read_dm_tpdo_5(self, message):
    #     if self.tpdo_next_state != 5:
    #         self.tpdo_next_state = 0
    #         self.next_data = None
    #         return
    #     self.next_data["tf"] = time.time()
    #     self.next_data["can_time_capture_time_us"] = message[
    #         "Sensor output.Capture Timestamp"
    #     ].raw
    #     self.data.append(self.next_data)
    #     self.tpdo_next_state = 0
    #     self.next_data = None


def get_labels(args):

    interface = args.interface

    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")
    dm = AllcanDm(network, args)
    rail = Rail(network)

    dm.start_tpdo_readings(rail)
    dm.node.nmt.state = "OPERATIONAL"
    logger.info("frame_reset...")
    rail.frame_reset()
    logger.info("frame_reset done.")
    rail.frame_move(0)
    rail.frame_servo.save_pp_mode_target_velocity(1000)
    dm.data = []
    rail.frame_move(2000)
    rail.frame_move(0)
    dm.node.nmt.state = "PRE-OPERATIONAL"
    time.sleep(0.1)
    data = dm.data.copy()

    # Initialize an empty dictionary
    labels = {}

    for reading in data:
        label = reading["label"]
        if label not in labels:
            labels[label] = []
        labels[label].append(reading)

    theta_degrees = -4.7
    dms = {}
    for label in labels:
        # Clockwise Rotation angle in degrees and radians
        theta_rad = math.radians(theta_degrees)  # Convert degrees to radians

        label_positions = []
        for reading in labels[label]:
            pos_rail = reading["pos_rail"]
            x_mm = reading["x_mm"]
            y_mm = reading["y_mm"]

            # Adjust x_mm for camera rotation
            x_prime = x_mm * math.cos(theta_rad) + y_mm * math.sin(theta_rad)

            label_position = pos_rail - x_prime
            label_positions.append(label_position)

        # Calculate the average label position
        average_label_position = sum(label_positions) / len(label_positions)

        # Calculate the standard deviation
        mean = average_label_position
        variance = sum((lp - mean) ** 2 for lp in label_positions) / len(
            label_positions
        )
        std_dev = math.sqrt(variance)
        dms[label] = {}
        dms[label]["pos_rail"] = mean
        dms[label]["label"] = label
        dms[label]["theta"] = theta_degrees
        # print(f"Theta={theta_degrees} - Label {label} Position : {average_label_position:.2f} mm  Standard Deviation: {std_dev:.2f} mm  samples {len(labels[label])}")

    dms_list = list(dms.values())
    dms_list_sorted = sorted(dms_list, key=lambda x: x["pos_rail"])
    dms = dms_list_sorted

    # in the code below, it is assumed that the rotation is small
    for d in dms:
        pos = d["pos_rail"]
        label = d["label"]
        while True:
            rail.frame_move(pos)
            pos_rail = rail.frame_servo.get_actual_position()
            reading = dm.get_dm_reading_sdo()
            x_mm = reading["x_mm"]
            y_mm = reading["y_mm"]
            angle = reading["angle"]

            # logger.info(f"{label} - x_mm={x_mm}")
            if abs(x_mm) <= 0.5:
                d["pos_rail"] = pos_rail
                d["x_mm"] = x_mm
                d["y_mm"] = y_mm
                d["angle"] = angle
                break
            pos = pos_rail - x_mm
        logger.info(f"Label {label} Position : {pos_rail:.2f} mm ")

    rail.frame_move(0)
    network.disconnect()
    return dms


def add_dm_shared_arguments(parser):
    parser.add_argument(
        "--interface", type=str, required=True, default="can0", help="CANbus interface"
    )
    parser.add_argument("--node_id", type=int, required=True, help="Node ID")
    parser.add_argument("--eds-filename", type=str, required=True, help="ALLCAN-DM eds")
    parser.add_argument(
        "--threshold",
        type=int,
        default=2350,
        help="Convolution Threshold - typically 1900-2500, default:2350",
    )
    parser.add_argument(
        "--led", type=int, default=15, help="LED power - typically 20-24, default:15"
    )
    parser.add_argument("--exposure", type=int, default=300, help="Exposure time in us")
    parser.add_argument(
        "--dm-size-mm", type=int, default=23, help="Datamatrix size (edge)"
    )
    parser.add_argument(
        "--dm-size", type=int, default=16, help="Datamatrix number of cells"
    )
    parser.add_argument(
        "--nominal_distance",
        type=int,
        default=100,
        help="Nominal distance  from lens to target (mm)",
    )
    parser.add_argument(
        "--broadcast", type=int, default=0, help="Broadasts image on port 1265"
    )
    parser.add_argument(
        "--ignore-vl53",
        type=int,
        default=0,
        help="Ignores VL53 sensor - uses the nominal distance",
    )
    parser.add_argument(
        "--operation-mode",
        type=int,
        default=0,
        help="0 datamatrix Singe / 1 datamatrix Dense / 2 1D Barcode",
    )
    parser.add_argument(
        "--datamatrix-dense-offset",
        type=int,
        default=0,
        help="y-offset for datamatrix dense mode",
    )

    parser.add_argument(
        "--decode-max-time-ms",
        type=int,
        default=10,
        help="decode max time ms",
    )

    parser.add_argument(
        "--gain",
        type=int,
        default=1,
        help="Gain",
    )

    parser.add_argument(
        "--barrier",
        type=int,
        default=40,
        help="fast barrier",
    )

    parser.add_argument(
        "--step",
        type=int,
        default=1,
        help="fastStep",
    )

    parser.add_argument(
        "--epsilon",
        type=int,
        default=25,
        help="DBSCAN Epsilon",
    )

    parser.add_argument(
        "--minpoints",
        type=int,
        default=2,
        help="DBSCAN min points",
    )

    parser.add_argument(
        "--trans_type",
        type=int,
        default=1,
        help="dm result transmission type sub0 = 0 CANOPEN sub0 = 1 TCP/IP 2 tcp test 3 udp test ",
    )

    parser.add_argument(
        "--target_ip",
        type=str,
        default="",
        help="Target IP address for TCP/IP communication",
    )

    parser.add_argument(
        "--source_ip",
        type=str,
        default="",
        help="Source IP address (device IP)",
    )


    parser.add_argument(
        "--target_udp_port",
        type=int,
        default=5000,
        help="Target UDP port for UDP communication",
    )
