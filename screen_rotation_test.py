import cv2
import numpy as np
import cv2
from pylibdmtx.pylibdmtx import encode
import subprocess
import time
import canopen
import time
import argparse
import sys

import matplotlib.pyplot as plt
import subprocess
from loguru import logger
from screen_shared import (
    get_screen_info, 
    generate_datamatrix, 
    get_image_datamatrix,
    camera_to_screen, 
    get_camera_rotation_angle,
    find_camera_parameters
    )
from shared import (
    AllcanDm,
    add_dm_shared_arguments,
    SYNC_TIME,
    check_eds_filename,
    uint64_to_string,
)
from get_broadcast import receive_broadcast_single




def main():

    # Initialize logger
    logger.remove()

    parser = argparse.ArgumentParser(description="DataMatrix code misread test.")
    add_dm_shared_arguments(parser)
    parser.add_argument(
        "--screen-name",
        type=str,
        required=False,
        default="",
        help="Name of the screen. If not given, will list the screens and exit.",
    )


    simulated_args=False
    if simulated_args:
        # Simulate command-line arguments
        test_args = [
            "python3", 
            "./tests/screen_distortion_test.py",
            "--interface", "can0",
            "--node_id", "4",
            "--eds-filename", "ALLCAN-DATAMATRIX.eds",
            "--threshold", "2350",
            "--led", "0",
            "--exposure", "6000",
            "--dm-size-mm", "23",
            "--dm-size", "16",
            "--nominal_distance", "100",
            "--screen-name", "eDP-1"
        ]

        # Parse the simulated arguments
        args = parser.parse_args(test_args[2:])  # Exclude the script name
    else:
        args = parser.parse_args()
    
    eds_filename = args.eds_filename
    interface = args.interface
    screen_name = args.screen_name

    if screen_name == "":
        print(f"Please use one of the following screens as --screen-name paramater")
        screens = get_screen_info()
        for screen in screens.values():
            print(
                f"{screen['name']} (Resolution={screen['width_px']}x{screen['height_px']}, {screen['width_mm']}mm x {screen['height_mm']}mm)"
            )
        return 0

    screen = get_screen_info()[screen_name]

    check_eds_filename(eds_filename)

    logger.add(sys.stdout, level="INFO", format="{time} - {level} - {message}")

    




    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")

    dm = AllcanDm(network, args)

    # Log device information
    logger.info(
        f"ALLCAN DM at node {dm.node_id} / hardware: {dm.version} / version: {dm.version} / S/N: 0x{dm.serial_number:x}"
    )

    # Get and log configuration
    config = dm.get_config_dm()
    logger.info(
        f"ALLCAN-DM config: exposure: {config['exposure']} / LED: {config['led']} / threshold: {config['threshold']} "
        f"/ dm cells: {config['dm_size']} / dm size mm: {config['dm_size_mm']} / nominal distance mm: {config['nominal_distance_mm']}"
    )
    dm.start_tpdo_readings_no_callback()
    network.sync.start(0.01)
    dm.node.nmt.state = "OPERATIONAL"
        
    allcan_dm_image = receive_broadcast_single()
    H = allcan_dm_image.shape[0]
    W = allcan_dm_image.shape[1]

    h=None
    h2=  np.array([
        [ 4.08853393e-01, -2.09410100e-02, -3.00195081e+02],
        [ 1.95160593e-02,  4.07779948e-01, -1.50719787e+02],
        [ 5.00760698e-07, -4.62287985e-06,  1.00000000e+00]
    ])

    if h is None:
        h,_ = find_camera_parameters(screen, camera=None)
    
    print(f"homography= {h}")
    
    camera_center_x,camera_center_y=camera_to_screen(h,[W//2,H//2])
    camera_center_x=int(camera_center_x)
    camera_center_y=int(camera_center_y)
    camera_x0,camera_y0=camera_to_screen(h,[0,0])
    camera_xf,camera_yf=camera_to_screen(h,[W,H])
    camera_rotation_angle= get_camera_rotation_angle(h)

    print(f"Camera at {round(camera_center_x)},{round(camera_center_y)} angle {camera_rotation_angle:.1f}")
    

    cv2.namedWindow("FullScreen", cv2.WND_PROP_FULLSCREEN)
    cv2.setWindowProperty("FullScreen", cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)



    fail_count = 0
    err_max = 0
    err_sum = 0
    angles = []
    errors = []

    t0 = time.time()
    angle_zero_start_time = None  # Track when dm_angle first becomes zero
    dx_mm = 0
    dy_mm = 0


    datamatrix_img=generate_datamatrix("123456HC654321", output_path=None)


    timeout_error_list=[]
    big_error_list=[]
    

    for angle in range(0,3600):
        rotation_angle = angle/10
        result = get_image_datamatrix(screen,datamatrix_img, rotation_angle+camera_rotation_angle, camera_center_x, camera_center_y)
        cv2.imshow("FullScreen", result)
        cv2.waitKey(1)
        time.sleep(0.1)
        timeout=False
        t0_timeout=time.time()
        while True:
            dm.node.tpdo[4].wait_for_reception()
            reading = {}
            reading["status"] = dm.node.tpdo[1]["Sensor output.Status"].raw
            if reading["status"] == 0:
                break
            if time.time()-t0_timeout>1:
                timeout=True
                break
        if(timeout):
            logger.error(f"Timeout at angle {rotation_angle}")
            timeout_error_list.append(rotation_angle)
            continue

        t0 = time.time()

        while True:
            dm.node.tpdo[4].wait_for_reception()
            reading = {}
            reading["status"] = dm.node.tpdo[1]["Sensor output.Status"].raw
            reading["label_0-7"] = dm.node.tpdo[3][
                "Sensor output.Encoded string 0-7"
            ].raw
            reading["label_8-15"] = dm.node.tpdo[4][
                "Sensor output.Encoded string 8-15"
            ].raw
            reading["x_px"] = dm.node.tpdo[1]["Sensor output.Posx px"].raw
            reading["y_px"] = dm.node.tpdo[1]["Sensor output.Posy px"].raw
            reading["x_mm"] = dm.node.tpdo[2]["Sensor output.Posx mm x10"].raw / 10
            reading["y_mm"] = dm.node.tpdo[2]["Sensor output.Posy mm x10"].raw / 10
            reading["distance_mm"] = dm.node.tpdo[2][
                "Sensor output.Distance mm"
            ].raw
            reading["angle"] = dm.node.tpdo[1]["Sensor output.Angle fine"].raw / 100
            reading["angle_zxing"] = dm.node.tpdo[2]["Sensor output.Angle"].raw
            # Convert and decode
            a = rotation_angle
            if a > 180:
                a -= 360
            a = -a
            if reading["status"] == 0:

                dm_angle = reading["angle"]
                dm_angle_zxing = reading["angle_zxing"]
                err = (dm_angle - a + 180) % 360 - 180
                if abs(err) > err_max:
                    err_max = abs(err)
                err_sum += abs(err)
                angles.append(a)
                errors.append(err)
                if abs(err)>1:
                    big_error_list.append([a,err])

                average_error = np.mean(errors)
                std_error = np.std(errors)
                rms_error = np.sqrt(np.mean(np.square(errors)))

                logger.info(
                    f"angle: {a:.1f}  angle_read: {dm_angle:.1f} angle_zxing: {dm_angle_zxing}  | deg- error: {err:.1f} deg, error max over all angles: {err_max:.1f} deg,  rms_error: {rms_error:.1f} deg"
                )
                break
            if (time.time() - t0 > 5):  # when brodcasting images there is a large delay
                logger.error(f"angle: {a:.1f}  Failed to read the datamatrix!")
                break

    cv2.destroyAllWindows()
    network.disconnect()

    average_error = np.mean(errors)
    std_error = np.std(errors)
    rms_error = np.sqrt(np.mean(np.square(errors)))
    print(f"Max error: {err_max:.1f} degrees")
    print(f"Average error: {average_error:.1f} degrees")
    print(f"Error rms: {rms_error:.1f} degrees")
    print(f"Error standard deviation: {std_error:.1f} degrees^2")
    print(f"Failed to read: {timeout_error_list}")
    print(f"errors above 1 degree (in degrees):")
    print(f"  Angle [degree]    Error [degree]")
    for err in big_error_list:
        print(f"  {err[0]:6.1f}  : {err[1]:6.1f}")

    plt.figure(figsize=(10, 6))
    plt.plot(angles, errors, label="error", color="blue" , marker=".", linestyle="", markersize=3)
    plt.xlabel("Datamatrix Rotation Angle (degrees)")
    plt.ylabel("Measurement Error (degrees)")
    plt.title("ALLCAN-DM Rotation Measurement")
    plt.legend()
    plt.grid()
    plt.show(block=False)  # Display the plot without blocking the code execution
    plt.savefig(
        "./tmp/allcan-dm angular error.png", format="png", dpi=600
    )  # dpi=300 for high resolution
    plt.pause(5)  # Pause for 5 seconds
    plt.close()  # Close the plot window automatically after 5 seconds

    if fail_count == 0:
        logger.info(f"Test result: OK")
    else:
        logger.error(f"Test result: FAIL")


if __name__ == "__main__":
    main()
