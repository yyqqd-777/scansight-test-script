import cv2
import numpy as np
from pylibdmtx.pylibdmtx import encode
from PIL import Image
import os
import subprocess

def print_file_with_options(file_path, printer_name=None, paper_size="A4"):
    # Ensure the file exists
    if not os.path.isfile(file_path):
        print(f"Error: The file '{file_path}' does not exist.")
        return

    # Construct the lp command
    lp_command = ["lp", "-o", f"media={paper_size}"]

    # Add the printer option if a specific printer is chosen
    if printer_name:
        lp_command.extend(["-d", printer_name])

    # Add the file to be printed
    lp_command.append(file_path)

    print(f"Printing {file_path} to printer {printer_name} with paper size {paper_size}")
    print(f"lp command: {lp_command}")
    
    # Execute the command
    try:
        subprocess.run(lp_command, check=True)
        print("Print job sent successfully.")
    except subprocess.CalledProcessError as e:
        print(f"Error while printing: {e}")



import cv2
import numpy as np
from pylibdmtx.pylibdmtx import encode
from PIL import Image, ImageFont, ImageDraw

def create_datamatrix_on_a4(text_to_encode, requested_size_mm, num_cells=16,dpi=300):
    size_mm = lambda requested_size_mm: np.poly1d(np.polyfit( [15, 18.4, 21.7, 29.3],[20, 25, 30, 40], 1))(requested_size_mm)

    a4_width_pixels = int(8.27 * dpi)  # 2480 pixels (A4 width in inches * DPI)
    a4_height_pixels = int(11.69 * dpi)  # 3508 pixels (A4 height in inches * DPI)

    #cells="16x16"
    cells=f"{num_cells}x{num_cells}"

    a4_image = np.ones((a4_height_pixels, a4_width_pixels), dtype=np.uint8) * 255
    encoded = encode(text_to_encode.encode('utf-8'), size=cells)
    dm_image = Image.frombytes('RGB', (encoded.width, encoded.height), encoded.pixels)
    dm_image = dm_image.convert('L')  # Convert to grayscale
    dm_image_cv = np.array(dm_image)

    data_matrix_size_pixels = int((size_mm(requested_size_mm) / 25.4) * dpi)

    scaled_matrix = cv2.resize(dm_image_cv, (data_matrix_size_pixels, data_matrix_size_pixels), interpolation=cv2.INTER_NEAREST)

    x_offset = (a4_width_pixels - scaled_matrix.shape[1]) // 2
    y_offset = (a4_height_pixels - scaled_matrix.shape[0]) // 2

    a4_image[y_offset:y_offset + scaled_matrix.shape[0], x_offset:x_offset + scaled_matrix.shape[1]] = scaled_matrix

    font_scale = 2  
    font_thickness = 2  
    font = cv2.FONT_HERSHEY_SIMPLEX  # Font type
    text_size = cv2.getTextSize(text_to_encode, font, font_scale, font_thickness)[0]
    
    text_x = (a4_width_pixels - text_size[0]) // 2
    text_y = 200 +y_offset + scaled_matrix.shape[0] + text_size[1] + 20  # Positioning below Data Matrix

    cv2.putText(a4_image, text_to_encode, (text_x, text_y), font, font_scale, (0, 0, 0), font_thickness)

    filename = f"{requested_size_mm}_mm-{num_cells}_cells_datamatrix_a4.png"
    cv2.imwrite(filename, a4_image)
    return filename




sizes=[20,  30,  40]
cells=[14,16,20]
for size in sizes:
    for cell in cells:
    # Example usage
        if cell>14:
            text_to_encode = f"{size} mm-AB-zx-{cell}"
        else:
            text_to_encode = f"{size}mm-{cell}"

        filename=create_datamatrix_on_a4(text_to_encode, size,cell)
        print_file_with_options(filename, printer_name="ricoh", paper_size="A4")
