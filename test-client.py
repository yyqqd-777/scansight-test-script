#!/usr/bin/python3
"""
Filename: test-client.py
Date: 2024-07-11
Description: Works with the test-server on the Novatek to run the tests
Tests possible:
   - decode single image: send image to target, decode and show results
   - decode full folder: send each image to target, decode on target and show results (including timing and video)
   - capture and decode: get images and decoding result from target, and show the results (including timing and video), save captured images

Note:   Depends on test_protocol.proto. 
        From project root, run: 
            - cd tests && protoc --python_out=. test_protocol.proto && cd - 


Changelog: 



"""

import zmq
import numpy as np
import os
import subprocess
import csv
import sys
import signal
import cv2
import argparse
import shutil
from datetime import datetime
#import test_protocol_pb2 as imaging_pb2  # Import the generated protobuf module



# Atomic flag to indicate if the loop should continue running
keep_running = True




def import_protobuf_module(module_name, proto_file, output_dir='.'):
    """
    Attempts to import a protobuf module. If it fails, or if there's a TypeError due to descriptor issues, 
    regenerates it from the .proto file.
    """
    try:
        module = __import__(module_name)
        return module
    except (ImportError, TypeError) as e:
        print(f"Error encountered: {e}")
        print(f"Failed to import {module_name}. Regenerating from {proto_file}...")

        # Remove potentially corrupted .py file
        proto_py_file = os.path.join(output_dir, module_name + ".py")
        if os.path.exists(proto_py_file):
            os.remove(proto_py_file)
            print(f"Removed old protobuf Python file: {proto_py_file}")

        # Regenerate from .proto file
        protoc_command = [
            'protoc',
            '--python_out=' + output_dir,
            '--proto_path=' + output_dir,
            os.path.join(output_dir, proto_file)
        ]
        result = subprocess.run(protoc_command, capture_output=True, text=True)
        if result.returncode != 0:
            print("Failed to regenerate the protobuf module:")
            print(result.stdout)
            print(result.stderr)
            sys.exit(1)  # Exit if we cannot regenerate the module

        # Try importing the newly generated module
        return __import__(module_name)
    



# Import the protobuf module at the start of your script
imaging_pb2 = import_protobuf_module('test_protocol_pb2', 'test_protocol.proto', './tests')

def has_display():
    return  bool(os.environ.get('DISPLAY', None))


def signal_handler(sig, frame):
    global keep_running
    print("Interrupt signal received. Exiting gracefully...")
    keep_running = False


def read_and_prepare_image(image_path):
    img = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)

    # Ensure the image was read properly
    if img is None:
        raise ValueError(f"Failed to read the image at {image_path}")

    height, width = img.shape
    image_bytes = img.tobytes()
    image_message = imaging_pb2.Image()
    image_message.width = width
    image_message.height = height
    image_message.data = image_bytes
    return image_message


def print_code_reading(reading):

    print(f"Frame Count: {reading.frame_count}")
    print(f"Frame Acquisition Time (ms): {reading.frame_aq_time_ms}")
    print(f"Validity: {'True' if reading.valid else 'False'}")
    print(f"Data: {reading.data}")
    print(f"DataMatrix Position px: ({reading.datamatrix_pos.x}, {reading.datamatrix_pos.y})")
    print(f"DataMatrix Position mm: ({(reading.datamatrix_pos_mm10.x/10):.1f}, {(reading.datamatrix_pos_mm10.y/10):.1f})")
    print(f"Angle: {reading.angle}")
    print(f"Angle Fine: {(reading.angle_fine/100.0)}")
    corners = ", ".join(f"({corner.x}, {corner.y})" for corner in reading.dm_corners[:4])
    print(f"Corners: {corners}")


    print(f"Coordinates Found: {reading.coords_found}")
    print(f"Center of the coords: ({reading.center.x}, {reading.center.y})")
    print(f"Size of the coords: ({reading.size.x}, {reading.size.y})")
    print(f"Crop Corner: ({reading.crop_corner.x}, {reading.crop_corner.y})")
    print(f"Crop Size: ({reading.crop_size.x}, {reading.crop_size.y})")

    print(f"Max Conv Value: {reading.convolution_max}")
    print(f"Min Conv Value: {reading.convolution_min}")

    # Handling DataMatrix cluster points
    datamatrix_cluster_points = [p for p in reading.datamatrix_cluster]
    print(f"DataMatrix Cluster: {len(datamatrix_cluster_points)} points")

    print("Timing (ms): (reference only)")
    print(f"   Total: {reading.times.total / 1000.0:.1f} ms")
    print(f"   Resize: {reading.times.resize / 1000.0:.1f} ms")
    print(f"   Convolve: {reading.times.convolve / 1000.0:.1f} ms")
    print(f"   Find Coordinates: {reading.times.find_coords / 1000.0:.1f} ms")
    print(f"   Find Clusters: {reading.times.find_clusters / 1000.0:.1f} ms")
    print(f"   Find Center: {reading.times.find_center / 1000.0:.1f} ms")
    print(f"   Crop and Blur: {reading.times.crop_and_blur / 1000.0:.1f} ms")
    print(f"   ZXing: {reading.times.zxing / 1000.0:.1f} ms")
    print(f"   Fill Result: {reading.times.fill_result / 1000.0:.1f} ms")


def createImageBase(image, response_full):

    # Plot each coordinate with a small blue circle
    for coord in response_full.last_decoding.coords:
        cv2.circle(image, (coord.x, coord.y), 3, (255, 0, 0), -1)

    # Plot each coordinate of the datamatrix cluster with a green circle
    for coord in response_full.last_decoding.datamatrix_cluster:
        cv2.circle(image, (coord.x, coord.y), 3, (0, 255, 0), -1)

    # Shorter variable names for convenience
    decoding = response_full.last_decoding
    center = decoding.center
    size = decoding.size
    crop_corner = decoding.crop_corner
    crop_size = decoding.crop_size

    # Calculate top-left and bottom-right corners for the green rectangle
    green_top_left = (center.x - size.x // 2, center.y - size.y // 2)
    green_bottom_right = (center.x + size.x // 2, center.y + size.y // 2)

    # Draw the green rectangle
    cv2.rectangle(image, green_top_left, green_bottom_right, (0, 255, 0), 2)
    cv2.circle(image, (center.x, center.y), 7, (0, 0, 0), -1)
    cv2.circle(image, (center.x, center.y), 5, (0, 255, 0), -1)
    cv2.circle(image, (center.x, center.y), 2, (0, 0, 0), -1)

    # Calculate top-left and bottom-right corners for the red rectangle
    red_top_left = (crop_corner.x, crop_corner.y)
    red_bottom_right = (crop_corner.x + crop_size.x, crop_corner.y + crop_size.y)

    # Draw the red rectangle
    cv2.rectangle(image, red_top_left, red_bottom_right, (0, 0, 255), 2)
    cv2.circle(image, (center.x, center.y), 7, (0, 0, 0), -1)
    cv2.circle(image, (center.x, center.y), 5, (0, 0, 255), -1)
    cv2.circle(image, (center.x, center.y), 2, (0, 0, 0), -1)

    datamatrix_pos = response_full.last_decoding.datamatrix_pos
    angle = response_full.last_decoding.angle
    angle_fine = response_full.last_decoding.angle_fine/100.0
    valid = response_full.last_decoding.valid

    if valid:
        # Draw the yellow circle at datamatrix_pos
        cv2.circle(image, (datamatrix_pos.x, datamatrix_pos.y), 7, (0, 0, 0), -1)
        cv2.circle(image, (datamatrix_pos.x, datamatrix_pos.y), 5, (0, 255, 255), -1)
        cv2.circle(image, (datamatrix_pos.x, datamatrix_pos.y), 2, (0, 0, 0), -1)
        # Draw the yellow rectangle
        points = [(coord.x, coord.y) for coord in decoding.dm_corners]
        # Draw the DM box
        for i in range(len(points)):
            start_point = points[i]
            end_point = points[(i + 1) % len(points)]  # This makes the last point connect to the first
            image = cv2.line(image, start_point, end_point, (0, 255, 255), 2)  # Yellow line with thickness of 1

        text = f"{angle} deg / {angle_fine:.1f} deg  "
        text_size, _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        img_width = image.shape[1]

        if datamatrix_pos.x + text_size[0] + 20 > img_width:  # Near the right edge
            text_x = datamatrix_pos.x - text_size[0] - 10
        else:  # Near the left edge or enough space on the right
            text_x = datamatrix_pos.x + 10

        text_y = datamatrix_pos.y - 5
        cv2.rectangle(
            image,
            (text_x - 2, text_y + 2),
            (text_x + text_size[0] + 2, text_y - text_size[1] - 2),
            (255, 255, 255),
            cv2.FILLED,
        )
        cv2.putText(
            image,
            text,
            (text_x, text_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (0, 0, 0),
            1,
            cv2.LINE_AA,
        )

    return image


def createImage(img, response_full, n_total, n_decoded, filepath, t_max_s, t_avg_s):
    image = createImageBase(img, response_full)
    # Define the font and initial positions
    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = 0.4
    font_thickness = 1
    line_type = cv2.LINE_AA

    # Get text details from the response_full
    decoding = response_full.last_decoding
    corners = ", ".join(f"({corner.x}, {corner.y})" for corner in decoding.dm_corners[:4])
    text_lines = [
        f"Total: {n_total} Decoded {n_decoded}  Failed: {n_total-n_decoded} Percentage Failed: { (100.0*((n_total-n_decoded)/n_total)):.2f}",
        f"===========================================",
        f"Validity: {decoding.valid}",
        f"Data: {decoding.data}",
        f"DataMatrix Position (yellow): ({decoding.datamatrix_pos.x}, {decoding.datamatrix_pos.y}) [pixel]",
        f"DataMatrix Position mm: ({(decoding.datamatrix_pos_mm10.x/10):.1f}, {(decoding.datamatrix_pos_mm10.y/10):.1f}) [mm]",

        f"Angle: {decoding.angle} [degrees]",        
        f"Angle Fine: {(decoding.angle_fine / 100.0):.1f} [degrees]",
        f"Corners: {corners}",
        f"===========================================",
        f"Convolution value max {decoding.convolution_max} , min {decoding.convolution_min}",
        f"Total number of points: {decoding.coords_found}",
        f"DataMatrix Cluster (green): {len(decoding.datamatrix_cluster)} points",
        f"Crop (red): ({decoding.crop_corner.x}, {decoding.crop_corner.y}), size: ({decoding.crop_size.x}, {decoding.crop_size.y})",
        f"===========================================",
        f"Timing (ms) reference only.",
        f"Decoding time: max: {(t_max_s*1000):.1f} ms  average: {(t_avg_s*1000):.1f}",
        f"   Total: {decoding.times.total / 1000.0:.1f} ms",
        f"   Resize: {decoding.times.resize / 1000.0:.1f} ms",
        f"   Convolve: {decoding.times.convolve / 1000.0:.1f} ms",
        f"   Find Coordinates: {decoding.times.find_coords / 1000.0:.1f} ms",
        f"   Find Clusters: {decoding.times.find_clusters / 1000.0:.1f} ms",
        f"   Find Center: {decoding.times.find_center / 1000.0:.1f} ms",
        f"   Crop and Blur: {decoding.times.crop_and_blur / 1000.0:.1f} ms",
        f"   ZXing: {decoding.times.zxing / 1000.0:.1f} ms",
        f"   Fill Result: {decoding.times.fill_result / 1000.0:.1f} ms",
        f"===========================================",
        f"File: {filepath}",
    ]

    # Calculate the required height for the text area
    text_height = 20 * len(text_lines)  # 20 pixels per line

    # Create a new image with extra space for text
    extended_image = cv2.copyMakeBorder(
        image, 0, text_height, 0, 0, cv2.BORDER_CONSTANT, value=[255, 255, 255]
    )

    # Add the text to the extended area
    y0, dy = image.shape[0] + 15, 15

    for i, line in enumerate(text_lines):
        y = y0 + i * dy
        cv2.putText(
            extended_image,
            line,
            (10, y),
            font,
            font_scale,
            (0, 0, 0),
            font_thickness,
            line_type,
        )

    cropped = get_image_from_proto(response_full.debug_images.imgCropped)
    if cropped.size != 0:
        cropped = cv2.cvtColor(cropped, cv2.COLOR_GRAY2BGR)
        # Get the dimensions of the cropped image
        cropped_height, cropped_width = cropped.shape[:2]
        image_height, image_width = extended_image.shape[:2]
        img_height, img_width = img.shape[:2]
        x, y = image_width - cropped_width - 3, img_height + 50

        # Make sure the region in 'img' where 'cropped' will be pasted is within bounds
        if (
            y + cropped_height > extended_image.shape[0]
            or x + cropped_width > extended_image.shape[1]
        ):
            raise ValueError(
                "Cropped image exceeds the boundaries of the original image"
            )

        # Paste the cropped image onto the original image at the specified coordinates
        try:
            extended_image[y : y + cropped_height, x : x + cropped_width] = cropped
        except:
            pass

    return extended_image




def decode_image_cmd(socket, filename, threshold):

    # single image, always debug
    cmd_start = imaging_pb2.CommandRequest()
    cmd_start.command = imaging_pb2.CommandRequest.DECODE_DEBUG_ON
    socket.send(cmd_start.SerializeToString())

    response_bytes = socket.recv()
    response_basic = imaging_pb2.CommandResponseBasic()
    response_basic.ParseFromString(response_bytes)
    if not response_basic.success:
        print(f"Error: {response_basic.message}")
        return

    # Step 1: Create and send the command request message for DECODE_START
    cmd_start = imaging_pb2.CommandRequest()
    cmd_start.command = (
        imaging_pb2.CommandRequest.DECODE_START
    )  # Use the DECODE_START command
    image_message = read_and_prepare_image(filename)
    cmd_start.image.CopyFrom(image_message)
    cmd_start.threshold = threshold
    socket.send(cmd_start.SerializeToString())
    print("Sent DECODE_START command with image")

    # Receive the response from the server for DECODE_START
    response_bytes = socket.recv()
    response_basic = imaging_pb2.CommandResponseBasic()
    response_basic.ParseFromString(response_bytes)
    if not response_basic.success:
        print(f"Error: {response_basic.message}")
        return

    # Step 2: Create and send the command request message for DECODE_NEXT
    cmd_next = imaging_pb2.CommandRequest()
    cmd_next.command = (
        imaging_pb2.CommandRequest.DECODE_NEXT
    )  # Use the DECODE_NEXT command
    cmd_next.image.CopyFrom(image_message)
    cmd_next.threshold = threshold

    # Send the DECODE_NEXT command to the server
    socket.send(cmd_next.SerializeToString())
    print("Sent DECODE_NEXT command with image")

    # Receive the response from the server for DECODE_NEXT
    response_bytes = socket.recv()
    response_full = imaging_pb2.CommandResponseFull()
    response_full.ParseFromString(response_bytes)

    print_code_reading(response_full.last_decoding)

    # Save debug images if debugging is enabled
    save_prefix = "./tmp/"
    if response_full.debug_images.imgOriginal.data:
        save_image_from_data(
            response_full.debug_images.imgOriginal.data,
            response_full.debug_images.imgOriginal.width,
            response_full.debug_images.imgOriginal.height,
            save_prefix + "original.png",
        )
    if response_full.debug_images.imgSmall.data:
        save_image_from_data(
            response_full.debug_images.imgSmall.data,
            response_full.debug_images.imgSmall.width,
            response_full.debug_images.imgSmall.height,
            save_prefix + "small.png",
        )
    if response_full.debug_images.imgThreshold.data:
        save_image_from_data(
            response_full.debug_images.imgThreshold.data,
            response_full.debug_images.imgThreshold.width,
            response_full.debug_images.imgThreshold.height,
            save_prefix + "threshold.png",
        )
    if response_full.debug_images.imgCropped.data:
        save_image_from_data(
            response_full.debug_images.imgCropped.data,
            response_full.debug_images.imgCropped.width,
            response_full.debug_images.imgCropped.height,
            save_prefix + "cropped.png",
        )

    # Step 3: Create and send the command request message for DECODE_STOP
    cmd_stop = imaging_pb2.CommandRequest()
    cmd_stop.command = (
        imaging_pb2.CommandRequest.DECODE_STOP
    )  # Use the DECODE_STOP command

    # Send the DECODE_STOP command to the server
    socket.send(cmd_stop.SerializeToString())
    print("Sent DECODE_STOP command")

    # Receive the response from the server for DECODE_STOP
    response_bytes = socket.recv()
    response_basic.ParseFromString(response_bytes)
    if not response_basic.success:
        print(f"Error: {response_basic.message}")
    else:
        print("Decode mode stopped successfully.")

    image = cv2.imread(filename, cv2.IMREAD_GRAYSCALE)
    image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)

    image = createImage(
        image,
        response_full,
        1,
        1,
        filename,
        response_full.last_decoding.times.total,
        response_full.last_decoding.times.total,
    )

    if (has_display()):
        # Display the image and wait for a key press
        cv2.imshow("Decoded Image with Plots", image)
        cv2.waitKey(0)
        cv2.destroyAllWindows()
        


def is_valid_pgm(file_path):
    # Attempt to read the image
    image = cv2.imread(file_path, cv2.IMREAD_GRAYSCALE)
    # Check if the image was successfully read
    return image is not None


def get_pgm_files(folder_path):
    files = os.listdir(folder_path)
    pgm_files = sorted([f for f in files if f.endswith(".pgm")])
    pgm_files_info = [
        {"filepath": os.path.join(folder_path, f), "filename": f}
        for f in pgm_files
        if is_valid_pgm(os.path.join(folder_path, f))
    ]
    return pgm_files_info


def decode_folder_images(socket, folder_path, threshold, debug):

    cmd_start = imaging_pb2.CommandRequest()
    if debug:
        cmd_start.command = imaging_pb2.CommandRequest.DECODE_DEBUG_ON
    else:
        cmd_start.command = imaging_pb2.CommandRequest.DECODE_DEBUG_OFF
    socket.send(cmd_start.SerializeToString())

    response_bytes = socket.recv()
    response_basic = imaging_pb2.CommandResponseBasic()
    response_basic.ParseFromString(response_bytes)
    if not response_basic.success:
        print(f"Error: {response_basic.message}")
        return

    # Step 1: Create and send the command request message for DECODE_START
    cmd_start = imaging_pb2.CommandRequest()
    cmd_start.command = (
        imaging_pb2.CommandRequest.DECODE_START
    )  # Use the DECODE_START command
    socket.send(cmd_start.SerializeToString())

    response_bytes = socket.recv()
    response_basic = imaging_pb2.CommandResponseBasic()
    response_basic.ParseFromString(response_bytes)
    if not response_basic.success:
        print(f"Error: {response_basic.message}")
        return

    files = get_pgm_files(folder_path)
    results = []
    total = 0
    decoded = 0
    tmax = 0
    tacc = 0

    output_video_path = "./tmp/output_video.mp4"
    fps = 10
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")  # Use the 'mp4v' codec for H.264
    out = None  # cv2.VideoWriter(output_video_path, fourcc, fps, frame_size)

    for file in files:
        if not keep_running:
            break
        filepath = file["filepath"]
        filename = file["filename"]
        if os.path.exists(filepath):
            print(f"{filepath}")
            cmd = imaging_pb2.CommandRequest()
            cmd.command = imaging_pb2.CommandRequest.DECODE_NEXT
            image_message = read_and_prepare_image(filepath)
            cmd.image.CopyFrom(image_message)
            cmd.threshold = threshold
            socket.send(cmd.SerializeToString())

            response_bytes = socket.recv()
            response = imaging_pb2.CommandResponseFull()
            response.ParseFromString(response_bytes)

            if response.last_decoding.valid:
                decoded += 1
                total += 1

            result = {
                "filename": filename,
                "valid": response.last_decoding.valid,
                "posx": response.last_decoding.datamatrix_pos.x,
                "posy": response.last_decoding.datamatrix_pos.y,
                "posx_mm": (response.last_decoding.datamatrix_pos_mm10.x/10.0),
                "posy_mm": (response.last_decoding.datamatrix_pos_mm10.y/10.0),
                "angle": response.last_decoding.angle,
                "angle_fine": (response.last_decoding.angle_fine / 100.0),
                "decoded_string": response.last_decoding.data,
                "total_time_us": response.last_decoding.times.total,
                "resize_time_us": response.last_decoding.times.resize,
                "convolve_time_us": response.last_decoding.times.convolve,
                "find_coords_time_us": response.last_decoding.times.find_coords,
                "find_clusters_time_us": response.last_decoding.times.find_clusters,
                "find_center_time_us": response.last_decoding.times.find_center,
                "crop_and_blur_time_us": response.last_decoding.times.crop_and_blur,
                "zxing_time_us": response.last_decoding.times.zxing,
                "fill_result_time_us": response.last_decoding.times.fill_result,
                "filepath": filepath,
            }
            results.append(result)

            if response.last_decoding.times.total > tmax:
                tmax = response.last_decoding.times.total

            tacc += response.last_decoding.times.total

            image = cv2.imread(filepath, cv2.IMREAD_GRAYSCALE)
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
            image = createImage(
                image,
                response,
                total,
                decoded,
                filepath,
                tmax / 1e6,
                tacc / total / 1e6,
            )

            if out is None:
                height, width = image.shape[0:2]
                frame_size = (width, height)  # Replace with the size of your images
                out = cv2.VideoWriter(output_video_path, fourcc, fps, frame_size)
            out.write(image)
            
            total += 1
            if response.last_decoding.valid:
                decoded += 1
            if (has_display()):
                cv2.imshow("Decoded Image with Plots", image)
                cv2.waitKey(1)

    cmd_stop = imaging_pb2.CommandRequest()
    cmd_stop.command = (
        imaging_pb2.CommandRequest.DECODE_STOP
    )  # Use the DECODE_STOP command

    # Send the DECODE_STOP command to the server
    socket.send(cmd_stop.SerializeToString())
    response_bytes = socket.recv()
    print("Sent DECODE_STOP command")

    headers = results[0].keys()
    with open("./tmp/decode.csv", mode="w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=headers)
        writer.writeheader()
        for result in results:
            writer.writerow(result)
    print(f"Results saved in ./tmp/decode.csv")
    print(f"Total: {total}  decoded: {decoded}")

    if has_display():
        if keep_running:
            cv2.waitKey(0)
        cv2.destroyAllWindows()
    return results


def get_image_from_proto(img_pb):
    # Create a numpy array from the raw image data
    data = np.frombuffer(img_pb.data, dtype=np.uint8)
    # Reshape the array based on the image width and height
    image = data.reshape((img_pb.height, img_pb.width))
    return image


def timing(socket,n_frames, threshold):
    cmd_start = imaging_pb2.CommandRequest()
    cmd_start.command = imaging_pb2.CommandRequest.DECODE_DEBUG_OFF
    socket.send(cmd_start.SerializeToString())

    response_bytes = socket.recv()
    response_basic = imaging_pb2.CommandResponseBasic()
    response_basic.ParseFromString(response_bytes)
    if not response_basic.success:
        print(f"Error: {response_basic.message}")
        return

    cmd_start = imaging_pb2.CommandRequest()
    cmd_start.command = (
        imaging_pb2.CommandRequest.TIMING
    )  # Use the DECODE_START command
    cmd_start.threshold = threshold
    cmd_start.nFrames=n_frames
    socket.send(cmd_start.SerializeToString())

    response_bytes = socket.recv()
    response = imaging_pb2.CommandResponseBasic()
    response.ParseFromString(response_bytes)
    if not response.success:
        print(f"Error: {response.message}")
        return
    
    print("\n=====================================")
    print("TIMES:")
    print(f"    Maximum: {response.tMax_us / 1000.0:.1f} ms")
    print(f"    Mean time: {response.tMean_us / 1000.0:.1f} ms")
    print(f"    StdDev: {response.tStd_us / 1000.0:.1f} ms")
    
    # Printing histogram
    for i, count in enumerate(response.tHistogram_us):
        if count > 0:  # Print only non-zero bins
            print(f"[{i}ms , <{i + 1}ms]: {count}")

    decoded = response.nFramdesDecoded
    nFrames = response.nFrames
    failed = nFrames - decoded
    failure_rate = (failed * 100.0 / nFrames) if nFrames else 0

    print(f"Frames: {nFrames} Decoded: {decoded} Failed: {failed} ({failure_rate:.1f}%)")
    print("\n=====================================\n")

 




def capture_and_decode(socket, n_frames, threshold, debug):

    cmd_start = imaging_pb2.CommandRequest()
    if debug:
        cmd_start.command = imaging_pb2.CommandRequest.DECODE_DEBUG_ON
    else:
        cmd_start.command = imaging_pb2.CommandRequest.DECODE_DEBUG_OFF
    socket.send(cmd_start.SerializeToString())

    response_bytes = socket.recv()
    response_basic = imaging_pb2.CommandResponseBasic()
    response_basic.ParseFromString(response_bytes)
    if not response_basic.success:
        print(f"Error: {response_basic.message}")
        return

    # Step 1: Create and send the command request message for DECODE_START
    cmd_start = imaging_pb2.CommandRequest()
    cmd_start.command = (
        imaging_pb2.CommandRequest.CAPTURE_AND_DECODE_START
    )  # Use the DECODE_START command
    socket.send(cmd_start.SerializeToString())

    response_bytes = socket.recv()
    response_basic = imaging_pb2.CommandResponseBasic()
    response_basic.ParseFromString(response_bytes)
    if not response_basic.success:
        print(f"Error: {response_basic.message}")
        return

    save_folder = f"./tmp/capture-decode-{datetime.now().strftime('%Y-%m-%d-%H-%M')}"

    # If the path exists, erase it and its contents
    if os.path.exists(save_folder):
        shutil.rmtree(save_folder)

    # Create the path
    os.makedirs(save_folder)

    output_video_path = "./tmp/output_video.mp4"
    fps = 10
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")  # Use the 'mp4v' codec for H.264
    out = None  # cv2.VideoWriter(output_video_path, fourcc, fps, frame_size)

    results = []
    total = 0
    decoded = 0
    tmax = 0
    tacc = 0
    for frame in range(n_frames):
        if not keep_running:
            break

        filename = f"capture-{frame:05}.pgm"
        filepath = f"{save_folder}/{filename}"
        print(f"{filepath}")
        cmd = imaging_pb2.CommandRequest()
        cmd.command = imaging_pb2.CommandRequest.CAPTURE_AND_DECODE_NEXT
        cmd.threshold = threshold
        socket.send(cmd.SerializeToString())

        response_bytes = socket.recv()
        response = imaging_pb2.CommandResponseFull()
        response.ParseFromString(response_bytes)

        total += 1

        result = {
            "filename": filename,
            "valid": response.last_decoding.valid,
            "posx": response.last_decoding.datamatrix_pos.x,
            "posy": response.last_decoding.datamatrix_pos.y,
            "posx_mm": response.last_decoding.datamatrix_pos_mm10.x,
            "posy_mm": response.last_decoding.datamatrix_pos_mm10.y,            
            "angle": response.last_decoding.angle,
            "angle_fine": response.last_decoding.angle_fine,
            "decoded_string": response.last_decoding.data,
            "total_time_us": response.last_decoding.times.total,
            "resize_time_us": response.last_decoding.times.resize,
            "convolve_time_us": response.last_decoding.times.convolve,
            "find_coords_time_us": response.last_decoding.times.find_coords,
            "find_clusters_time_us": response.last_decoding.times.find_clusters,
            "find_center_time_us": response.last_decoding.times.find_center,
            "crop_and_blur_time_us": response.last_decoding.times.crop_and_blur,
            "zxing_time_us": response.last_decoding.times.zxing,
            "fill_result_time_us": response.last_decoding.times.fill_result,
            "full_path": filepath,
        }
        results.append(result)
        if response.last_decoding.valid:
            decoded += 1

        image = get_image_from_proto(response.debug_images.imgCaptured)
        cv2.imwrite(filepath, image)

        if response.last_decoding.times.total > tmax:
            tmax = response.last_decoding.times.total

        tacc += response.last_decoding.times.total

        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        image = createImage(
            image, response, total, decoded, filepath, tmax / 1e6, tacc / total / 1e6
        )

        if out is None:
            height, width = image.shape[0:2]
            frame_size = (width, height)  # Replace with the size of your images
            out = cv2.VideoWriter(output_video_path, fourcc, fps, frame_size)
        out.write(image)
        if has_display():
            cv2.imshow("Decoded Image with Plots", image)
            cv2.waitKey(1)

    out.release()
    cmd_stop = imaging_pb2.CommandRequest()
    cmd_stop.command = (
        imaging_pb2.CommandRequest.CAPTURE_AND_DECODE_STOP
    )  # Use the DECODE_STOP command

    # Send the DECODE_STOP command to the server
    socket.send(cmd_stop.SerializeToString())
    response_bytes = socket.recv()

    print("Sent DECODE_STOP command")

    headers = results[0].keys()
    with open("./tmp/decode.csv", mode="w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=headers)
        writer.writeheader()
        for result in results:
            writer.writerow(result)
    print(f"Results saved in ./tmp/decode.csv")
    if keep_running and has_display():
            cv2.waitKey(0)
    if has_display():
        cv2.destroyAllWindows()
    return results


def save_image_from_data(image_data, width, height, output_filename):
    """Helper function to save an image from binary data."""
    # Convert the byte data to an image array assuming grayscale
    image_array = np.frombuffer(image_data, dtype=np.uint8).reshape((height, width))
    cv2.imwrite(output_filename, image_array)
    print(f"Image saved as {output_filename}")


def str_to_bool(value):
    if value.lower() == 'true':
        return True
    elif value.lower() == 'false':
        return False
    else:
        raise argparse.ArgumentTypeError(f"Invalid value '{value}': must be 'true' or 'false'")



def main():
    parser = argparse.ArgumentParser(description="Image Processing Tool")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Command 1: Decode a single image
    decode_single = subparsers.add_parser("decode-single", help="Decode a single image, debug always on")
    decode_single.add_argument(
        "--filename", required=True, help="Path to the image file"
    )
    decode_single.add_argument(
        "--threshold", type=int, required=True, help="Threshold for decoding"
    )

    # Command 2: Decode a dataset
    decode_dataset = subparsers.add_parser(
        "decode-dataset",
        help="Decode images in a specified folder - debug always on",
    )
    decode_dataset.add_argument(
        "--folder", required=True, help="Folder containing images"
    )
    decode_dataset.add_argument(
        "--threshold", type=int, required=True, help="Threshold for decoding"
    )


    # Command 3: Capture and decode
    capture_decode = subparsers.add_parser(
        "capture-and-decode",
        help=" Capture images and decode them - debug on or off",
    )
    capture_decode.add_argument(
        "--threshold", type=int, required=True, help="Threshold for decoding"
    )
    capture_decode.add_argument(
        "--num-frames", type=int, required=True, help="Number of frames to capture"
    )
    capture_decode.add_argument(
        "--debug-decode",        
        type=str_to_bool,
        required=True,
        help="Enables debugging in the decoder (must be 'true' or 'false')",
    )

    # Command 4: Quit server
    decode_single = subparsers.add_parser("quit", help="Asks test-server (running on target) to exit")



    # Command 5: Timing
    timing = subparsers.add_parser(
        "timing",
        help="Get datamatrix processing times - do not include image capture",
    )
    timing.add_argument(
        "--threshold", type=int, required=True, help="Threshold for decoding"
    )
    timing.add_argument(
        "--num-frames", type=int, required=True, help="Number of frames to capture"
    )
    

    args = parser.parse_args()
    if args.command is None:
        parser.print_help()
    else:
        process_command(args)





def process_command(args):
    signal.signal(signal.SIGINT, signal_handler)
    context = zmq.Context()
    socket = context.socket(zmq.REQ)  # Change from zmq.PUSH to zmq.REQ
    socket.connect("tcp://10.0.30.210:5555")
    #socket.connect("tcp://192.168.10.112:5555")

    print("Processing command:", args.command)
    if args.command == "decode-single":
        print("Decoding single image:", args.filename)
        decode_image_cmd(
            socket,
            args.filename,
            args.threshold,
        )
    elif args.command == "decode-dataset":
        print("Decoding dataset in folder:", args.folder)
        decode_folder_images(socket, args.folder, args.threshold, True)
    elif args.command == "capture-and-decode":                
        print("Capturing and decoding")
        capture_and_decode(socket, args.num_frames, args.threshold, args.debug_decode)

    elif args.command == "timing":
        print("Starting timing")
        timing(socket, args.num_frames, args.threshold)
    elif args.command == "quit":
        cmd = imaging_pb2.CommandRequest()
        cmd.command = imaging_pb2.CommandRequest.QUIT
        socket.send(cmd.SerializeToString())

    socket.close()
    context.term()


if __name__ == "__main__":
    import_protobuf_module('test_protocol_pb2', 'test_protocol.proto', './tests')
    main()
    exit(0)
