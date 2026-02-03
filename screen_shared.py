import cv2
import numpy as np
import cv2
from pylibdmtx.pylibdmtx import encode
import subprocess
import random
import shutil
import re
import subprocess
import tempfile
# from shared import (
#     add_dm_shared_arguments,
#     SYNC_TIME,
#     check_eds_filename,
#     uint64_to_string,
# )
from get_broadcast import receive_broadcast_single


def is_valid_resolution(res_str):
    # Regular expression to match 'widthxheight+offset_x+offset_y'
    pattern = r"^\d+x\d+\+\d+\+\d+$"

    # Check if the string matches the pattern
    return bool(re.match(pattern, res_str))



def get_screen_info():
    screen_info = {}
    # Use xrandr to get screen details
    result = subprocess.run(["xrandr"], stdout=subprocess.PIPE)
    output = result.stdout.decode("utf-8")

    for line in output.splitlines():
        if "connected" in line:
            if line.split()[1] != "connected":
                continue
            screen_name = line.split()[0]
            resolution_str = None
            for s in line.split():
                if is_valid_resolution(s):
                    resolution_str = s
                    break
            width_px = int(resolution_str.split("x")[0])
            height_px = int(resolution_str.split("x")[1].split("+")[0])
            height_mm = line.split()[-1]
            height_mm = int(height_mm.replace("mm", ""))
            width_mm = line.split()[-3]
            width_mm = int(width_mm.replace("mm", ""))
            screen_info[screen_name] = {
                "name": screen_name,
                "width_px": width_px,
                "height_px": height_px,
                "width_mm": width_mm,
                "height_mm": height_mm,
            }

    return screen_info


def generate_datamatrix(data, output_path=None):
    try:
        # Create a temporary file
        with tempfile.NamedTemporaryFile(suffix=".png",delete=True) as temp_file:
            temp_file_name = (
                temp_file.name
            )  # Temporary file name (it will be deleted after use)

            # Construct the command to generate the Data Matrix
            command = [
                "write_datamatrix",
                "--size",
                "16x16",
                "--scheme",
                "C40",
                temp_file_name,  # Use the temporary file path
                f"{data}",
            ]
            subprocess.run(command, check=True)

            # If you want to move the temporary file to the desired location
            # for output_path, you can use shutil or rename method
            if output_path is not None:
                shutil.copyfile(temp_file_name, output_path)
            ret = cv2.imread(temp_file_name, cv2.IMREAD_GRAYSCALE)
            return ret


    except subprocess.CalledProcessError as e:
        print("Error generating Data Matrix with write_datamatrix:", e)
        return None
    except Exception as e:
        print(f"Unexpected error: {e}")
        return None


def make_square(datamatrix):
    height, width = datamatrix.shape[:2]
    if height == width:
        return datamatrix  # Already square

    # Crop rows from the top and bottom if height > width
    if height > width:
        excess = height - width
        trim_top = excess // 2
        trim_bottom = excess - trim_top
        datamatrix_square = datamatrix[trim_top : height - trim_bottom, :]
    # Crop columns from the left and right if width > height
    else:
        excess = width - height
        trim_left = excess // 2
        trim_right = excess - trim_left
        datamatrix_square = datamatrix[:, trim_left : width - trim_right]

    return datamatrix_square



def place_datamatrix_on_image_transparent(datamatrix, img, x, y, scale, angle):
    # Ensure the Data Matrix is square and scale it
    datamatrix = make_square(datamatrix)
    scaled_datamatrix = cv2.resize(
        datamatrix, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST
    )

    # Create a white background 1.5 times the size of the Data Matrix
    bg_height = int(scaled_datamatrix.shape[0] * 1.5)
    bg_width = int(scaled_datamatrix.shape[1] * 1.5)
    background = np.full((bg_height, bg_width), 255, dtype=np.uint8)  # White background

    # Center the Data Matrix on the white background
    y_offset = (bg_height - scaled_datamatrix.shape[0]) // 2
    x_offset = (bg_width - scaled_datamatrix.shape[1]) // 2
    background[
        y_offset : y_offset + scaled_datamatrix.shape[0],
        x_offset : x_offset + scaled_datamatrix.shape[1],
    ] = scaled_datamatrix

    # Rotate the Data Matrix on the white background
    h, w = background.shape
    rotation_center = (w // 2, h // 2)  # Rotation center at the center of the background
    rotation_matrix = cv2.getRotationMatrix2D(rotation_center, angle, 1)
    rotated_datamatrix = cv2.warpAffine(
        background, rotation_matrix, (w, h), flags=cv2.INTER_NEAREST, borderValue=255
    )

    # Calculate overlay bounds to center rotated_datamatrix on (x, y)
    y1 = max(0, y - rotated_datamatrix.shape[0] // 2)
    y2 = min(img.shape[0], y1 + rotated_datamatrix.shape[0])
    x1 = max(0, x - rotated_datamatrix.shape[1] // 2)
    x2 = min(img.shape[1], x1 + rotated_datamatrix.shape[1])

    # Crop rotated_datamatrix if it exceeds the bounds
    rotated_datamatrix_cropped = rotated_datamatrix[: y2 - y1, : x2 - x1]

    # Create a mask where white pixels in the Data Matrix are transparent
    mask = cv2.inRange(rotated_datamatrix_cropped, 0, 254)  # Identify non-white areas
    mask_inv = cv2.bitwise_not(mask)  # Invert the mask to identify white areas

    # Extract regions from the background and Data Matrix
    img_region = img[y1:y2, x1:x2]
    datamatrix_region = cv2.bitwise_and(rotated_datamatrix_cropped, rotated_datamatrix_cropped, mask=mask)

    # Combine the regions
    combined = cv2.bitwise_and(img_region, img_region, mask=mask_inv)  # Keep the background where white
    combined += cv2.bitwise_and(datamatrix_region, datamatrix_region, mask=mask)  # Add the Data Matrix

    # Place the combined result back onto the original image
    overlay = img.copy()
    overlay[y1:y2, x1:x2] = combined

    return overlay


def place_datamatrix_on_image_opaque(datamatrix, img, x, y, scale, angle):
    # Ensure the Data Matrix is square and scale it
    datamatrix = make_square(datamatrix)
    scaled_datamatrix = cv2.resize(
        datamatrix, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST
    )

    # Create a white background 1.5 times the size of the Data Matrix
    bg_height = int(scaled_datamatrix.shape[0] * 1.5)
    bg_width = int(scaled_datamatrix.shape[1] * 1.5)
    background = np.full((bg_height, bg_width), 255, dtype=np.uint8)  # White background

    # Center the Data Matrix on the white background
    y_offset = (bg_height - scaled_datamatrix.shape[0]) // 2
    x_offset = (bg_width - scaled_datamatrix.shape[1]) // 2
    background[
        y_offset : y_offset + scaled_datamatrix.shape[0],
        x_offset : x_offset + scaled_datamatrix.shape[1],
    ] = scaled_datamatrix

    # Verify the background with centered Data Matrix before rotation
    # cv2.imwrite("centered_datamatrix.png", background)

    # Rotate the Data Matrix on the white background
    h, w = background.shape
    rotation_center = (
        w // 2,
        h // 2,
    )  # Set rotation center to the center of the background
    rotation_matrix = cv2.getRotationMatrix2D(rotation_center, angle, 1)
    rotated_datamatrix = cv2.warpAffine(
        background, rotation_matrix, (w, h), flags=cv2.INTER_NEAREST, borderValue=255
    )

    # Verify the rotated Data Matrix by saving it
    # cv2.imwrite("rotated_datamatrix.png", rotated_datamatrix)

    # Calculate overlay bounds to center rotated_datamatrix on (x, y)
    y1 = max(0, y - rotated_datamatrix.shape[0] // 2)
    y2 = min(img.shape[0], y1 + rotated_datamatrix.shape[0])
    x1 = max(0, x - rotated_datamatrix.shape[1] // 2)
    x2 = min(img.shape[1], x1 + rotated_datamatrix.shape[1])

    # Crop rotated_datamatrix if it exceeds the bounds
    rotated_datamatrix_cropped = rotated_datamatrix[: y2 - y1, : x2 - x1]

    # Overlay rotated Data Matrix onto the image
    overlay = img.copy()
    overlay[y1:y2, x1:x2] = rotated_datamatrix_cropped

    return overlay

def place_datamatrix_on_image(datamatrix, img, x, y, scale, angle):
    return place_datamatrix_on_image_opaque(datamatrix, img, x, y, scale, angle)

def get_image_datamatrix(screen,background_image,data, rotation_angle_deg, position_x, position_y):
    # Configuration
        
    datamatrix_size = 16
    scale_factor = 2.7392  # Scale factor for the Data Matrix

    screen_width= screen["width_px"]
    screen_height = screen["height_px"]
    screen_width = screen["width_px"]
    screen_height = screen["height_px"]
    screen_h_mm = screen["height_mm"]
    screen_w_mm = screen["width_px"]

    

    # Create blank image
    #image = np.full((screen_height, screen_width), 255, dtype=np.uint8)
    image = background_image.copy()

    # Generate Data Matrix
    if type(data)==type("abc"):
        datamatrix = generate_datamatrix(data)
    else:
        datamatrix =data

    result = place_datamatrix_on_image(
        datamatrix, image, position_x, position_y, scale_factor, rotation_angle_deg
    )
    return result


def generate_random_ascii_string(length=14):
    allowed_characters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return "".join(random.choices(allowed_characters, k=length))


def convert_to_color(image):
    # If image has 1 channel (grayscale), convert to 3-channel color
    if len(image.shape) == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)

    # If image has 3 channels (BGR or RGB), return as is
    if len(image.shape) == 3 and image.shape[2] == 3:
        return image

    # If image has 4 channels (RGBA), drop alpha and keep RGB
    if len(image.shape) == 3 and image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)

    return image  # In case there are unexpected cases





  


def find_black_disk(image):
    #image=cv2.imread("/home/test/projects/hc-datamatrix/tmp/circle_screen_1000_600_camera_NO_NO.png")

    if len(image.shape) == 3:  # Color image (3 channels)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        output_image = image.copy()
    else:
        gray = image
        output_image = cv2.cvtColor(
            image, cv2.COLOR_GRAY2BGR
        )  # Convert grayscale to color for visualization

    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    

    # _, blurred = cv2.threshold(
    #     blurred,            # Input image
    #     find_darkest_10_percent_color(blurred),               # Threshold value
    #     255,              # Maximum value to use if the threshold is exceeded
    #     cv2.THRESH_BINARY # Type of thresholding (binary)
    # )
    # cv2.imwrite("./tmp/thresold.png",blurred)
    blurred = cv2.Canny(blurred, 50, 150)  # Adjust thresholds as needed
    blurred = cv2.GaussianBlur(blurred, (5, 5), 0)
    cv2.imwrite("./tmp/blurred.png",blurred)


    circles = cv2.HoughCircles(
    blurred,
    cv2.HOUGH_GRADIENT,  # Hough method
    dp=1,             # Increased accumulator resolution
    minDist=15,          # Reduced minimum distance between circle centers
    param1=40,         # Higher threshold for the Canny edge detector
    param2=50,          # Lowered accumulator threshold for circle detection
    minRadius=4,        # Minimum radius of the circle
    maxRadius=20         # Maximum radius of the circle
)
    
    distance=50


    expected_radius_min=7
    expected_radius_max=8

    if distance==50:
        expected_radius_min=14
        expected_radius_max=20

    


    if circles is None:
        return None, output_image

    #print(f"circles={circles}")
    if len(circles) == 1:
        if len(circles[0])>1:
            return None, output_image
        
        
    if len(circles) != 1:
        return None, output_image

    
    circles = circles[0]
    if circles is None:
        return None, output_image

    if len(circles) != 1:
        return None, output_image
    
    if circles[0][2]<expected_radius_min or circles[0][2]>expected_radius_max:
        return None, output_image

    # Draw the circle and center point for visualization
    circle = circles[0]
    center = (int(circle[0]), int(circle[1]))
    radius = int(circle[2])

    # Draw a green circle
    cv2.circle(output_image, center, radius, (0, 255, 0), 1)

    # Draw a red dot at the center
    cv2.circle(output_image, center, 1, (0, 0, 255), -1)
    return circle, output_image


def screen_to_camera(hh, screen_point):
    """
    Transforms a point from screen coordinates to camera coordinates using a homography matrix.
    """
    h=hh.copy()
    if h is None or not isinstance(h, np.ndarray) or h.shape != (3, 3):
            raise ValueError("Homography matrix must be a 3x3 NumPy array.")

    # Add homogeneous coordinate (z = 1) to the screen point
    
    screen_point_h = np.array([screen_point[0], screen_point[1], 1], dtype=np.float32)

    # Apply the homography matrix
    camera_point_h = h @ screen_point_h
    camera_point_h /= camera_point_h[2]  # Normalize to make z = 1

    return [camera_point_h[0], camera_point_h[1]]



def camera_to_screen(hh, camera_point):
    """
    Computes the screen coordinates from a given camera coordinate using the inverse homography matrix.

    Parameters:
        h (np.ndarray): Homography matrix (3x3).
        camera_point (list or tuple): Camera coordinates [x, y].

    Returns:
        list: Screen coordinates [x, y].
    """
    h=hh.copy()
    # Ensure h is a valid 3x3 matrix
    if h is None or not isinstance(h, np.ndarray) or h.shape != (3, 3):
        raise ValueError("Homography matrix must be a 3x3 NumPy array.")

    # Compute the inverse of the homography matrix
    try:
        h_inv = np.linalg.inv(h)
    except np.linalg.LinAlgError:
        raise ValueError("Homography matrix is singular and cannot be inverted.")

    # Add homogeneous coordinate (z = 1) to the camera point
    camera_point_h = np.array([camera_point[0], camera_point[1], 1], dtype=np.float32)

    # Apply the inverse homography
    screen_point_h = h_inv @ camera_point_h
    screen_point_h /= screen_point_h[2]  # Normalize to make z = 1

    return [screen_point_h[0], screen_point_h[1]]





def screen_to_camera_bad(h, screen_point):
    """
    Transforms a point from screen coordinates to camera coordinates using a homography matrix.

    Parameters:
        h (np.ndarray): Homography matrix (3x3).
        screen_point (list or tuple): Screen coordinates [x, y].

    Returns:
        list: Camera coordinates [x, y].
    """
    screen_point_h = np.array([screen_point[0], screen_point[1], 1], dtype=np.float32)
    camera_point_h = h @ screen_point_h  # Apply the homography
    camera_point_h /= camera_point_h[2]  # Normalize to make z = 1
    return [camera_point_h[0], camera_point_h[1]]


def get_camera_rotation_angle(hh):
    """
    Computes the camera's rotation angle relative to the screen plane, assuming the camera is parallel to the screen.
    The function returns the angle in degrees.

    Parameters:
        h (np.ndarray): Homography matrix (3x3).

    Returns:
        float: The camera rotation angle in degrees.
    """
    h=hh.copy()
    if h.shape != (3, 3):
        raise ValueError("Homography matrix must be 3x3.")

    # Extract rotation vectors
    r1 = h[:, 0]  # First column of H
    r2 = h[:, 1]  # Second column of H

    # Normalize the vectors
    r1 /= np.linalg.norm(r1)
    r2 /= np.linalg.norm(r2)

    # Compute the rotation angle (rotation about Z-axis)
    angle_rad = np.arctan2(r1[1], r1[0])  # Y component over X component
    angle_deg = np.degrees(angle_rad)

    return angle_deg

def get_grid(window_name, screen,camera_xi=None,camera_yi=None,camera_xf=None,camera_yf=None):
    screen_coords = []
    camera_coords = []
    x_i = 0
    x_f = screen["width_px"]
    y_i = 0
    y_f = screen["height_px"]
    
    x_i=1*screen["width_px"]//3
    x_f=2*screen["width_px"]//3
    y_i = 1*screen["height_px"]//3
    y_f = 2*screen["height_px"]//3

    

    allcan_dm_image = receive_broadcast_single()
    H = allcan_dm_image.shape[0]
    W = allcan_dm_image.shape[1]

    step = 40

    for x_screen in range(x_i, x_f, step):
        for y_screen in range(y_i, y_f, step):
            background = (
                np.ones((screen["height_px"], screen["width_px"], 3), dtype=np.uint8)
                * 255
            )

            # Define the circle parameters (center, radius, color)
            center = (x_screen, y_screen)
            radius = (2 * screen["width_px"]) // screen["width_mm"]  # 2mm radius
            color = (0, 0, 0)  # Black color (in BGR)

            # Draw the circle on the image
            cv2.circle(background, center, radius, color, -1)  # -1 for a filled circle

            #cv2.namedWindow("FullScreen", cv2.WND_PROP_FULLSCREEN)
            #cv2.setWindowProperty(
            #    "FullScreen", cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN
            #)

            # Display the image in fullscreen mode
            cv2.imshow(window_name, background)

            # Wait for a key press to exit
            cv2.waitKey(300)
            
            allcan_dm_image = receive_broadcast_single()

            center, circle_image = find_black_disk(allcan_dm_image) #x,y,r
            if center is not None:
                # if center[2] < 5 or center[2] > 20:
                #     continue
                cv2.imwrite(
                    f"tmp/circle_screen_{x_screen}_{y_screen}_camera_{center[0]}_{center[1]}.png",
                    circle_image,
                )
                print(
                    f"Screen: {[x_screen,y_screen]}  -> Camera: {[center[0],center[1]]} "
                )
                screen_coords.append([x_screen, y_screen])
                camera_coords.append([center[0], center[1]])
            else:
                cv2.imwrite(
                    f"tmp/circle_screen_{x_screen}_{y_screen}_camera_NO_NO.png",
                    circle_image,
                )

    #cv2.destroyAllWindows()
    return screen_coords,camera_coords



def find_camera_parameters(window_name,screen, camera=None):
    allcan_dm_image = receive_broadcast_single()
    H = allcan_dm_image.shape[0]
    W = allcan_dm_image.shape[1]

    # screen_coords,camera_coords=get_grid(window_name,screen,camera_xi=None,camera_yi=None,camera_xf=None,camera_yf=None)
    # # Convert screen_coords to a NumPy array
    # screen_coords_np = np.array(screen_coords)

    # # Compute min and max with padding
    # camera_xi = np.min(screen_coords_np[:, 0]) - 200
    # camera_xf = np.max(screen_coords_np[:, 0]) + 200
    # camera_yi = np.min(screen_coords_np[:, 1]) - 200
    # camera_yf = np.max(screen_coords_np[:, 1]) + 200

    camera_xi=0
    camera_yi=0
    camera_xf=screen["width_px"]
    camera_yf=screen["height_px"]
    screen_coords,camera_coords=get_grid(window_name,screen,camera_xi,camera_yi,camera_xf,camera_yf)
    
    
    # Convert to numpy arrays
    camera_points = np.array(camera_coords, dtype=np.float32)
    screen_points = np.array(screen_coords, dtype=np.float32)

    camera_points_2d=camera_points.copy()
    screen_points_2d=screen_points.copy()
    h, _ = cv2.findHomography(screen_points_2d[:, :2], camera_points_2d[:, :2])
    print(f"h={h}")

    
    screen_coords_np = np.array(screen_coords, dtype=np.float32)
    camera_coords_np = np.array(camera_coords, dtype=np.float32)
    screen_coords_h = np.hstack((screen_coords_np, np.ones((screen_coords_np.shape[0], 1), dtype=np.float32)))

    # Predict camera points using the homography matrix
    predicted_points_h = (h @ screen_coords_h.T).T
    predicted_points_h /= predicted_points_h[:, 2][:, np.newaxis]  # Normalize to make z = 1
    predicted_points = predicted_points_h[:, :2]  # Extract x, y coordinates

    # Calculate the error
    errors = np.linalg.norm(predicted_points - camera_coords_np, axis=1)

    # Compile results
    err_max=0
    for i in range(len(screen_coords)):
        print(f"screen_point: {screen_coords[i]} predicted_point: {predicted_points[i].tolist()}, measured_point: {camera_coords[i]} error: {errors[i]}")
        if errors[i]>err_max:
            err_max=errors[i]
        
    print("Assuming circle error estimation to be random with zero average")
    print(f"homography Error max: {err_max} pixel")
    return h,err_max

