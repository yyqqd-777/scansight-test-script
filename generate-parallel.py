import cv2
import numpy as np

# Constants
dpi = 600
width_mm, height_mm = 210,297  # A4 dimensions in mm (landscape)
width_px, height_px = int(width_mm * dpi / 25.4), int(height_mm * dpi / 25.4)  # Convert mm to pixels

# Scaling factor to adjust for printer scaling
k = 1.0714  # k-1 is giving 28mm on the ricoh printer

line_distance_mm_text=30
# Scaled line properties
line_length_mm = 150 * k
line_distance_mm = 30 * k
line_width_mm = 0.2 * k
font_height_mm = 3  # Font height set to 3 mm

# Convert dimensions to pixels with scaling factor
line_length_px = int(line_length_mm * dpi / 25.4)
line_distance_px = int(line_distance_mm * dpi / 25.4)
line_width_px = max(1, int(line_width_mm * dpi / 25.4))  # Ensure width is at least 1 pixel
font_scale = .3*font_height_mm * dpi / (25.4 * 10)  # Font scale to ensure 3 mm height

# Create a blank gray A4 image
# Create a blank A4 image with a uniform gray background (20% brightness)
gray_value = int(0.8 * 255)  # Calculate 20% gray 1 is white
image = np.ones((height_px, width_px), dtype=np.uint8) * gray_value  # 20% gray background


# Calculate initial line positions (horizontal) with an offset from the top
offset = int(50 * dpi / 25.4)
center_x = width_px // 2
line1_y = offset - line_distance_px // 2
line2_y = offset + line_distance_px // 2
line3_y = line2_y + line_distance_px  # Third line, 30 mm below the second
line4_y = line3_y + line_distance_px  # Fourth line, 30 mm below the third
line_start_x = center_x - line_length_px // 2
line_end_x = center_x + line_length_px // 2

# Draw the horizontal lines
cv2.line(image, (line_start_x, line1_y), (line_end_x, line1_y), color=0, thickness=line_width_px)
cv2.line(image, (line_start_x, line2_y), (line_end_x, line2_y), color=0, thickness=line_width_px)
cv2.line(image, (line_start_x, line3_y), (line_end_x, line3_y), color=0, thickness=line_width_px)
cv2.line(image, (line_start_x, line4_y), (line_end_x, line4_y), color=0, thickness=line_width_px)

# Add labels for each line, 3mm high
cv2.putText(image, "line1", (line_end_x + 10, line1_y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color=0, thickness=2)
cv2.putText(image, "line2", (line_end_x + 10, line2_y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color=0, thickness=2)
cv2.putText(image, "line3", (line_end_x + 10, line3_y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color=0, thickness=2)
cv2.putText(image, "line4", (line_end_x + 10, line4_y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color=0, thickness=2)

# Add text indicating the distance between each pair of lines
distance_text = f"distance: {line_distance_mm_text:.1f} mm"
cv2.putText(image, distance_text, (line_end_x - 100, (line1_y + line2_y) // 2), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color=0, thickness=2)
cv2.putText(image, distance_text, (line_end_x - 100, (line2_y + line3_y) // 2), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color=0, thickness=2)
cv2.putText(image, distance_text, (line_end_x - 100, (line3_y + line4_y) // 2), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color=0, thickness=2)

# Save as PNG
cv2.imwrite("scaled_horizontal_parallel_lines_a4.png", image)
