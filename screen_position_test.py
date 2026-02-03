import cv2
import numpy as np
import cv2
from pylibdmtx.pylibdmtx import encode
from math import pi,sin,cos
import time
import canopen
import time
import argparse
import sys
import os
import csv
import random

import matplotlib.pyplot as plt
from loguru import logger
from screen_shared import (
    get_screen_info, 
    generate_datamatrix, 
    get_image_datamatrix,
    camera_to_screen, 
    screen_to_camera,
    get_camera_rotation_angle,
    find_camera_parameters,
    )
from shared import (
    AllcanDm,
    add_dm_shared_arguments,
    SYNC_TIME,
    check_eds_filename,
    uint64_to_string,
)
from get_broadcast import receive_broadcast_single


def generate_transformation_data(
    window_name,background_img,datamatrix_img, 
    camera_rotation_angle, 
    screen, 
    h, 
    camera_center_x, 
    camera_center_y, 
    dm, 
    refresh=True, 
    output_csv="./tmp/transformation_data.csv"
):
    """
    Generate real and measured points for transformation computation.

    Parameters:
        datamatrix_img: Input image for DataMatrix processing.
        camera_rotation_angle (float): Camera rotation angle in degrees.
        screen (dict): Dictionary with screen dimensions in pixels and mm.
        h (np.ndarray): Homography matrix.
        camera_center_x (int): X-coordinate of the camera center in pixels.
        camera_center_y (int): Y-coordinate of the camera center in pixels.
        dm: DataMatrix interface object to fetch measured data.
        refresh (bool): If False, loads from CSV if it exists; otherwise generates new data.
        output_csv (str): Path to the output CSV file.

    Returns:
        tuple: (real_points, measured_points) as lists of tuples.
    """
    # Check if CSV exists and refresh is False
    if not refresh and os.path.exists(output_csv):
        real_points = []
        measured_points = []
        with open(output_csv, mode='r') as file:
            reader = csv.reader(file)
            next(reader)  # Skip the header
            for row in reader:
                real_points.append((float(row[0]), float(row[1])))
                measured_points.append((float(row[2]), float(row[3])))
        return real_points, measured_points


    rotation_angle=0
    pos_px = []
    pos_mm = []



    logger.info('Generating points for mm calibration')

    for dx_mm in range(-60, 61, 5):
        for dy_mm in range(-60, 61, 5):
            # Calculate screen coordinates in mm, taking rotation into account
            angle = camera_rotation_angle * pi / 180            
            x_screen_mm = dx_mm * cos(-angle) - dy_mm * sin(-angle)
            y_screen_mm = dx_mm * sin(-angle) + dy_mm * cos(-angle)

            # Convert screen coordinates to pixels
            x_screen_px = round(x_screen_mm * screen["width_px"] / screen["width_mm"])
            y_screen_px = round(y_screen_mm * screen["height_px"] / screen["height_mm"])
            x_screen_px += camera_center_x
            y_screen_px += camera_center_y

            # Estimate camera position
    
            result = get_image_datamatrix(screen,background_img,datamatrix_img, rotation_angle+camera_rotation_angle, x_screen_px, y_screen_px)
            cv2.imshow(window_name, result)
            cv2.waitKey(1)
            time.sleep(0.1)


            # Simulate image processing
            timeout = False
            t0_timeout = time.time()
            while True:
                dm.node.tpdo[4].wait_for_reception()
                reading = {}
                reading["status"] = dm.node.tpdo[1]["Sensor output.Status"].raw
                if reading["status"] == 0:
                    break
                if time.time() - t0_timeout > 1:
                    timeout = True
                    break

            if timeout:
                continue  # Skip this iteration if there was a timeout

            # Receive broadcasted data
            dm.node.tpdo[4].wait_for_reception()
            if dm.node.tpdo[1]["Sensor output.Status"].raw==0:
                reading["x_px"] = dm.node.tpdo[1]["Sensor output.Posx px"].raw
                reading["y_px"] = dm.node.tpdo[1]["Sensor output.Posy px"].raw

                pos_mm.append((dx_mm, dy_mm))
                pos_px.append((reading["x_px"],reading["y_px"]))


    # Save to CSV
    
    
    with open(output_csv, mode='w', newline='') as file:
        writer = csv.writer(file)
        writer.writerow(["Real X (mm)", "Real Y (mm)", "Measured X (px)", "Measured Y (px)"])
        for mm, px in zip(pos_mm, pos_px):
            writer.writerow([mm[0], mm[1], px[0], px[1]])

    return pos_mm,pos_px



def compute_transformation(real_points, measured_points):
    """
    Computes a linear transformation from measured points to real points in mm.
    
    Parameters:
        real_points (list of tuples): Real-world coordinates [(x_real, y_real), ...].
        measured_points (list of tuples): Measured coordinates [(x_meas, y_meas), ...].
    
    Returns:
        np.ndarray: Transformation matrix to map measured to real coordinates.
    """
    # Prepare matrices for linear regression
    A = np.array([[x, y, 1] for x, y in measured_points])  # Augmented measured points
    B = np.array(real_points)  # Real points

    # Solve for transformation matrix using least squares
    T, _, _, _ = np.linalg.lstsq(A, B, rcond=None)
    
    return T



def predict_mm_int(measured_x, measured_y, transformation_matrix):
    """
    Predicts real-world coordinates (mm * 10) from measured coordinates using affine transformation.

    Parameters:
        measured_x (int): Measured x-coordinate in pixels.
        measured_y (int): Measured y-coordinate in pixels.
        transformation_matrix (list of list): 3x3 affine transformation matrix as float.

    Returns:
        tuple: Predicted real-world coordinates (x_mm10, y_mm10) as integers.
    """
    # Scale the transformation matrix by 10,000 and convert to int64
    scaled_matrix = []
    for row_index, row in enumerate(transformation_matrix):
        scaled_row = []
        for col_index, element in enumerate(row):
            scaled_value = int(round(element * 10000))  # Scale and convert to int
            scaled_row.append(scaled_value)
        scaled_matrix.append(scaled_row)

    # Augmented measured point (convert to int64)
    measured_point = [measured_x * 10000, measured_y * 10000, 10000]  # Homogeneous coordinates with scale factor

    # Perform matrix multiplication manually for affine transformation
    real_x = (
        measured_point[0] * scaled_matrix[0][0] +
        measured_point[1] * scaled_matrix[1][0] +
        measured_point[2] * scaled_matrix[2][0]
    )
    real_y = (
        measured_point[0] * scaled_matrix[0][1] +
        measured_point[1] * scaled_matrix[1][1] +
        measured_point[2] * scaled_matrix[2][1]
    )

    # Scale back to mm * 10 (divide by 100,000,000 due to additional scaling)
    x_mm10 = real_x // 10000000
    y_mm10 = real_y // 10000000

    # Return results as mm * 10
    return x_mm10 / 10, y_mm10 / 10





def predict_mm_float(measured_x, measured_y, transformation_matrix):
    """
    Predicts real-world coordinates (mm) from measured coordinates.
    
    Parameters:
        measured_x (float): Measured x-coordinate.
        measured_y (float): Measured y-coordinate.
        transformation_matrix (np.ndarray): Transformation matrix.
    
    Returns:
        tuple: Predicted real-world coordinates (x_mm, y_mm).
    """
    measured_point = np.array([measured_x, measured_y, 1])  # Augmented point
    real_point = measured_point @ transformation_matrix  # Apply transformation
    return real_point[0], real_point[1]


def predict_mm(measured_x, measured_y, transformation_matrix):
    return predict_mm_int(measured_x, measured_y, transformation_matrix)


def create_hello_image(allcan_dm_img_filename,screen):
    # Load your image
    image = cv2.imread(allcan_dm_img_filename, cv2.IMREAD_UNCHANGED)

    # Specify background dimensions
    background_height= screen["height_px"]
    background_width = screen["width_px"]

    # Create a white background
    background = np.ones((background_height, background_width, 3), dtype=np.uint8) * 255

    # Calculate new image dimensions
    scale_factor = 0.3
    new_width = int(background_width * scale_factor)
    aspect_ratio = image.shape[1] / image.shape[0]
    new_height = int(new_width / aspect_ratio)

    # Resize the image
    resized_image = cv2.resize(image, (new_width, new_height), interpolation=cv2.INTER_AREA)

    # Calculate position to center the image on the background
    x_offset = (background_width - new_width) // 2
    y_offset = (background_height - new_height) // 2

    # Paste the image onto the background
    background[y_offset:y_offset + new_height, x_offset:x_offset + new_width] = resized_image[:, :, :3]

    return background


def generate_compensation_image(camera_image, target_intensity=0.25):
    """
    Adjust the LCD image to create a uniform appearance for the camera.

    Args:
        camera_image_path (str): Path to the camera-captured image of the LCD displaying a uniform pattern.
        target_intensity (float): Desired uniform gray intensity (0 to 1) as perceived by the camera.

    Returns:
        np.ndarray: The compensation image to display on the LCD.
    """
    # Load the captured image (how the sensor perceives the LCD)
    if camera_image is None:
        raise ValueError("Invalid image path or image could not be loaded.")

    # Normalize the camera image to the range [0, 1]
    camera_image_normalized = camera_image / 255.0

    # Calculate the compensation mask
    compensation_mask = target_intensity / (camera_image_normalized + 1e-6)  # Avoid division by zero

    # Clip the values to stay within [0, 1]
    compensation_mask = np.clip(compensation_mask, 0, 1)

    # Scale the compensation mask to [0, 255]
    compensation_image = (compensation_mask * 255).astype(np.uint8)
    
    return compensation_image



def warp_and_paste(compensation_image, background_image, polygon_corners):
    """
    Warp the compensated image and paste it onto the background image within the specified polygon.

    Args:
        compensation_image (np.ndarray): The compensation image to be warped.
        background_image (np.ndarray): The background image to paste onto.
        polygon_corners (list): List of four corners [(x0, y0), (x1, y1), (x2, y2), (x3, y3)] defining the polygon.

    Returns:
        np.ndarray: The updated background image with the compensated image pasted.
    """
    # Define source points (corners of the compensation image)
    h, w = compensation_image.shape[:2]
    src_points = np.array([
        [0, 0],         # Top-left
        [w - 1, 0],     # Top-right
        [w - 1, h - 1], # Bottom-right
        [0, h - 1]      # Bottom-left
    ], dtype=np.float32)

    # Define destination points (polygon corners)
    dst_points = np.array(polygon_corners, dtype=np.float32)

    # Compute the perspective transform matrix
    M = cv2.getPerspectiveTransform(src_points, dst_points)

    # Warp the compensation image to the destination polygon (size of background_image)
    warped_image = cv2.warpPerspective(compensation_image, M, (background_image.shape[1], background_image.shape[0]))

    # Create a mask for blending
    mask = np.zeros(background_image.shape[:2], dtype=np.uint8)  # Grayscale mask
    cv2.fillConvexPoly(mask, dst_points.astype(int), 255)

    # Convert background to grayscale if it is also grayscale
    if len(background_image.shape) == 2:
        result = cv2.bitwise_and(background_image, cv2.bitwise_not(mask))  # Remove the polygon area from the background
        result += cv2.bitwise_and(warped_image, mask)  # Add the warped image
    else:
        # Handle if the background image is colored
        mask_colored = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)  # Convert mask to BGR
        warped_image_colored = cv2.cvtColor(warped_image, cv2.COLOR_GRAY2BGR)  # Convert warped to BGR
        result = cv2.bitwise_and(background_image, cv2.bitwise_not(mask_colored))  # Remove the polygon area
        result += cv2.bitwise_and(warped_image_colored, mask_colored)  # Add the warped image

    return result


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


    simulated_args=True
    if simulated_args:
        # Simulate command-line arguments
        test_args = [
            "python3", 
            "./tests/screen_position_test.py",
            "--interface", "can0",
            "--node_id", "4",
            "--eds-filename", "ALLCAN-DATAMATRIX.eds",
            "--threshold", "2350",
            "--led", "0",
            "--exposure", "4000", # exposure 4000 for no screw
            "--dm-size-mm", "23",
            "--dm-size", "16",
            "--nominal_distance", "102",
            "--screen-name", "eDP-1",
            "--broadcast", "1",
            "--ignore-vl53", "1" ,
        ]

        # Parse the simulated arguments
        args = parser.parse_args(test_args[2:])  # Exclude the script name
    else:
        args = parser.parse_args()
    
    
    print("Parsed Arguments:")
    for arg, value in vars(args).items():
        print(f"{arg}: {value}")
    
    eds_filename = args.eds_filename
    interface = args.interface
    screen_name = args.screen_name
    circle_radius=10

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

    
    window_name="FullScreen"
    cv2.namedWindow(window_name, cv2.WND_PROP_FULLSCREEN)
    cv2.setWindowProperty(window_name, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
    cv2.imshow(window_name,create_hello_image("hc-datamatrix.png",screen=screen))
    cv2.waitKey(1)




    network = canopen.Network()
    network.connect(channel=interface, bustype="socketcan")

    dm = AllcanDm(network, args)

    # Log device information
    logger.info(
        f"ALLCAN DM at node {dm.node_id} / hardware: {dm.version} / version: {dm.version} / S/N: 0x{dm.serial_number:x}"
    )

    # Get and log configuration
    config = dm.get_config_dm()
    logger.info(f"config={config}")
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
    print(f"camera image size: {W} x {H}")

    h=None
    h2= np.array([
        [0.4151848467415868, 0.011849992857521127,-304.3954162956046],
        [-0.011341811924678308, 0.41367551277446946,-111.06686814993968],
        [4.531151206878526e-06, -3.3119187280015755e-08,1.0]
        ])


    if h is None:
        h,_ = find_camera_parameters(window_name,screen, camera=None)
    
    print(f"h2= np.array([\n    [{h[0][0]}, {h[0][1]},{h[0][2]}],\n    [{h[1][0]}, {h[1][1]},{h[1][2]}],\n    [{h[2][0]}, {h[2][1]},{h[2][2]}]\n    ])")



    camera_center_x,camera_center_y=camera_to_screen(h,[W//2,H//2])
    camera_center_x=int(camera_center_x)
    camera_center_y=int(camera_center_y)

    camera_rotation_angle= get_camera_rotation_angle(h)

    datamatrix_img=generate_datamatrix("123456HC654321", output_path=None)

    print(f"Camera at {round(camera_center_x)},{round(camera_center_y)} angle {camera_rotation_angle:.1f}")


    compensate_image=False
    if compensate_image:
        image = np.full((screen["height_px"], screen["width_px"]), 200, dtype=np.uint8)
        cv2.imshow(window_name, image)
        cv2.waitKey(1)
        time.sleep(0.2)
        allcan_dm_image = receive_broadcast_single()
        compensation_image= generate_compensation_image(allcan_dm_image, target_intensity=0.60)    
        polygon_corners = [
            camera_to_screen(h, [0, 0]),
            camera_to_screen(h, [W, 0]),
            camera_to_screen(h, [W, H]),
            camera_to_screen(h, [0, H])
            ]
        background_image=warp_and_paste(compensation_image, image, polygon_corners)
    else:
        background_image=np.full((screen["height_px"], screen["width_px"]), 255, dtype=np.uint8)


    real_points, measured_points=generate_transformation_data(window_name,background_image,datamatrix_img,camera_rotation_angle, screen, h, camera_center_x, camera_center_y, dm,refresh=False)
    transformation_matrix = compute_transformation(real_points, measured_points)
    print(f"transformation_matrix= {transformation_matrix}")


    print("const int64_t transformation_matrix_100[3][2] = {")
    print("{" f"(int64_t)({transformation_matrix[0][0]}*10000),(int64_t)( {transformation_matrix[0][1]}*10000)" "}, // First row: a, b")
    print("{" f"(int64_t)({transformation_matrix[1][0]}*10000),  (int64_t)({transformation_matrix[1][1]}*10000)" "}, // Second row: d, e")
    print("{" f"(int64_t)({transformation_matrix[2][0]}*10000), (int64_t)({transformation_matrix[2][1]}*10000)" "}   // Third row: c, f")
    print ("};")

    
    

            

    t0 = time.time()
    angle_zero_start_time = None  # Track when dm_angle first becomes zero

  

    data=[]

    for ddx_mm in range (-70,71,10):
        for ddy_mm in range (-70,71,10):
            for drotation_angle in range(-180,180,45):     
                dx_mm = ddx_mm+ random.randint(-5, 5)                     
                dy_mm = ddy_mm+ random.randint(-5, 5)                     
                rotation_angle = drotation_angle+ random.randint(-20, 20)                     

                angle=camera_rotation_angle*pi/180
                x_screen_mm=dx_mm*cos(-angle)-dy_mm*sin(-angle)
                y_screen_mm=dx_mm*sin(-angle)+dy_mm*cos(-angle)
                

                x_screen_px=round(x_screen_mm*screen["width_px"]/screen["width_mm"])
                y_screen_px=round(y_screen_mm*screen["height_px"]/screen["height_mm"])
                x_screen_px+=camera_center_x
                y_screen_px+=camera_center_y

                dm_pos_in_camera_hat = screen_to_camera(h, [x_screen_px,y_screen_px])
                
                result = get_image_datamatrix(screen,background_image,datamatrix_img, -rotation_angle+camera_rotation_angle, x_screen_px, y_screen_px)
                cv2.imshow(window_name, result)
                cv2.waitKey(1)
                time.sleep(0.2)
                timeout=False
                t0_timeout=time.time()
                while True:
                    dm.node.tpdo[4].wait_for_reception()
                    reading = {}
                    reading["status"] = dm.node.tpdo[1]["Sensor output.Status"].raw
                    if reading["status"] == 0:
                        break
                    if time.time()-t0_timeout>.3:
                        timeout=True
                        break

                t0 = time.time()
                img=receive_broadcast_single()
                img_filename=f"tmp/dx_mm_{dx_mm:.1f}_dy_mm_{dy_mm:.1f}_x_hat_{dm_pos_in_camera_hat[0]:.1f}_y_hat_{dm_pos_in_camera_hat[1]:.1f}.png"
                cv2.imwrite(img_filename,img)

                while True:
                    dm.node.tpdo[4].wait_for_reception()
                    reading = {}
                    reading["status"] = dm.node.tpdo[1]["Sensor output.Status"].raw
                    reading["label_0-7"] = dm.node.tpdo[2][
                        "Sensor output.Encoded string 0-7"
                    ].raw
                    reading["label_8-15"] = dm.node.tpdo[3][
                        "Sensor output.Encoded string 8-15"
                    ].raw
                    reading["x_px"] = dm.node.tpdo[1]["Sensor output.Posx px"].raw
                    reading["y_px"] = dm.node.tpdo[1]["Sensor output.Posy px"].raw
                    reading["x_mm"] = dm.node.tpdo[4]["Sensor output.Posx mm x10"].raw / 10
                    reading["y_mm"] = dm.node.tpdo[4]["Sensor output.Posy mm x10"].raw / 10
                    reading["angle"] = dm.node.tpdo[1]["Sensor output.Angle fine"].raw / 100
                    reading["distance_mm"] = dm.node.tpdo[4]["Sensor output.Distance mm"].raw

                    #measured_x_mm, measured_y_mm = predict_mm(reading["x_px"], reading["y_px"], transformation_matrix)
                    measured_x_mm = reading["x_mm"]
                    measured_y_mm=  reading["y_mm"]

                    # Convert and decode
                    a = rotation_angle
                    if a > 180:
                        a -= 360
                    a = -a


                    if reading["status"] == 0:              
                        point={
                            "x_mm":dx_mm,
                            "y_mm":dy_mm,
                            "measured_x_mm": measured_x_mm,
                            "measured_y_mm": measured_y_mm,
                            "expected_x_px": dm_pos_in_camera_hat[0],
                            "expected_y_px": dm_pos_in_camera_hat[1],
                            "measured_x_px": reading["x_px"],
                            "measured_y_px": reading["y_px"],
                            "angle": rotation_angle,
                            "measured_angle": reading["angle"],
                            "img_filename":img_filename,
                        }
                        data.append(point)

                        logger.info(f"Point data: x_mm={dx_mm:.1f}, y_mm={dy_mm:.1f}, measured_x_mm={measured_x_mm:.1f}, measured_y_mm={measured_y_mm:.1f}, "
                            f"expected_x_px={dm_pos_in_camera_hat[0]:.1f}, expected_y_px={dm_pos_in_camera_hat[1]:.1f}, measured_x_px={reading["x_px"]}, measured_y_px={reading["y_px"]}, "
                            f"angle={rotation_angle:.1f}, measured_angle={reading["angle"]:.1f}",                                                 
                        )

                        break
                    if (time.time() - t0 > 5):  # when broadcasting images there is a large delay
                        break
                    break

    cv2.destroyAllWindows()
    network.disconnect()

    keys = ["measured_x_px", "measured_y_px", "expected_x_px", "expected_y_px",
            "measured_x_mm", "measured_y_mm", "x_mm", "y_mm", "measured_angle", "angle"]
    data_arrays = {key: np.array([point[key] for point in data]) for key in keys}

    # Calculate errors
    errors = {
        "x_px": data_arrays["measured_x_px"] - data_arrays["expected_x_px"],
        "y_px": data_arrays["measured_y_px"] - data_arrays["expected_y_px"],
        "x_mm": data_arrays["measured_x_mm"] - data_arrays["x_mm"],
        "y_mm": data_arrays["measured_y_mm"] - data_arrays["y_mm"],
        "angle": ((data_arrays["measured_angle"] - data_arrays["angle"] + 180) % 360) - 180
    }

    # Compute metrics
    metrics = {
        key: {
            "max_abs": np.max(np.abs(err)),
            "rms": np.sqrt(np.mean(err**2)),
            "std": np.std(err)
        }
        for key, err in errors.items()
    }

    # Print metrics
    for key, metric in metrics.items():
        print(f"{key.upper()} Errors:")
        print(f"  Max Absolute: {metric['max_abs']:.3f}")
        print(f"  RMS: {metric['rms']:.3f}")
        print(f"  Standard Deviation: {metric['std']:.3f}")
        print()


    # Lists for significant errors
   # Lists for significant errors with error values included
    significant_x_errors = [
        {"dx": point["x_mm"], "dy": point["y_mm"], "filename": point["img_filename"], "error": err}
        for point, err in zip(data, errors["x_mm"]) if abs(err) > 1
    ]

    significant_y_errors = [
        {"dx": point["x_mm"], "dy": point["y_mm"], "filename": point["img_filename"], "error": err}
        for point, err in zip(data, errors["y_mm"]) if abs(err) > 1
    ]

    significant_angle_errors = [
        {"dx": point["x_mm"], "dy": point["y_mm"], "filename": point["img_filename"], "error": err}
        for point, err in zip(data, errors["angle"]) if abs(err) > 1
    ]

    # Print results
    print("Significant X Errors (>1mm):")
    for error in significant_x_errors:
        print(error)

    print("\nSignificant Y Errors (>1mm):")
    for error in significant_y_errors:
        print(error)

    print("\nSignificant Angle Errors (>1 degree):")
    for error in significant_angle_errors:
        print(error)

        


    # plt.figure(figsize=(10, 6))
    # plt.plot(angles, errors, label="error", color="blue" , marker=".", linestyle="")
    # plt.xlabel("Datamatrix Rotation Angle (degrees)")
    # plt.ylabel("Measurement Error (degrees)")
    # plt.title("ALLCAN-DM Rotation Measurement")
    # plt.legend()
    # plt.grid()
    # plt.show(block=False)  # Display the plot without blocking the code execution
    # plt.savefig(
    #     "./tmp/allcan-dm angular error.png", format="png", dpi=600
    # )  # dpi=300 for high resolution
    # plt.pause(5)  # Pause for 5 seconds
    # plt.close()  # Close the plot window automatically after 5 seconds

    # if fail_count == 0:
    #     logger.info(f"Test result: OK")
    # else:
    #     logger.error(f"Test result: FAIL")


if __name__ == "__main__":
    main()
