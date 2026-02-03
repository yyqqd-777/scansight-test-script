import cv2
import numpy as np
from collections import defaultdict
from screen_shared import generate_datamatrix

def generate_combined_datamatrix(data_list, output_path=None, space=0.0):
    """
    Generates DataMatrix codes for a list of strings and combines them into a single image
    with specified spacing between the DataMatrix codes, on a white background, and adds
    50% of the height as white space to the top and bottom.

    :param data_list: List of strings to encode.
    :param output_path: Optional. Save the combined image to a file.
    :param space: Fraction of the original DataMatrix image's width to use as spacing (0-1).
    :return: OpenCV image with all DataMatrix codes combined horizontally with spacing.
    """
    images = [generate_datamatrix(data) for data in data_list]

    # Ensure all images have the same height by resizing
    max_height = max(img.shape[0] for img in images)
    images_resized = [
        cv2.resize(img, (int(img.shape[1] * max_height / img.shape[0]), max_height), interpolation=cv2.INTER_NEAREST)
        for img in images
    ]

    # Calculate spacing width based on the first image's width and the space fraction
    spacing_width = int(images_resized[0].shape[1] * space)
    if spacing_width > 0:
        # Create a blank spacer image with a white background
        if len(images_resized[0].shape) == 2:  # Grayscale image
            spacer = np.full((max_height, spacing_width), 255, dtype=images_resized[0].dtype)
        else:  # Color image
            spacer = np.full((max_height, spacing_width, images_resized[0].shape[2]), 255, dtype=images_resized[0].dtype)
    else:
        spacer = None

    # Combine images with spacing
    combined_image = images_resized[0]
    for img in images_resized[1:]:
        if spacer is not None:
            combined_image = cv2.hconcat([combined_image, spacer, img])
        else:
            combined_image = cv2.hconcat([combined_image, img])

    # Add white space (50% of height) to top and bottom
    top_bottom_height = max_height // 2
    if len(combined_image.shape) == 2:  # Grayscale image
        white_space = np.full((top_bottom_height, combined_image.shape[1]), 255, dtype=combined_image.dtype)
    else:  # Color image
        white_space = np.full((top_bottom_height, combined_image.shape[1], combined_image.shape[2]), 255, dtype=combined_image.dtype)

    # Add the white space
    combined_image = cv2.vconcat([white_space, combined_image, white_space])

    # Save the image if an output path is specified
    if output_path:
        cv2.imwrite(output_path, combined_image)

    return combined_image



def find_highest_indices(vector):

    max=0
    ind=0
    for i in range(len(vector)):
        if vector[i]>max:
            ind=i
            max=vector[i]
    
    return ind

def find_lowest_indices(vector):

    min=1e10
    ind=0
    for i in range(len(vector)):
        if vector[i]<min:
            ind=i
            min=vector[i]
    
    return ind

def find_line(image):
    # Convert to grayscale
    if len(image.shape)>2:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else:
        gray=image.copy()


    # Sum pixel values for each row
    H,W=gray.shape

    sum= np.zeros(H)

    for i in range(H):
        for j in range(W):            
            sum[i]+=gray[i][j]

    mid = len(sum) // 2
    lower_half = sum[:mid]  # First half
    upper_half = sum[mid:]  # Second half
    
    min_row=find_highest_indices(lower_half)-10
    max_row=mid+find_highest_indices(upper_half)+10

    
    # Slice row sums to the specified range
    restricted_row_sums = sum[min_row:max_row + 1]

    # Find the index of the row with the lowest sum in the restricted range
    lowest_row_index = np.argmin(restricted_row_sums) + min_row

    output_image = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)

    H,W= gray.shape

    cv2.line(output_image, (0, lowest_row_index), (W, lowest_row_index), (0, 255, 0), 2)


    
    # Show the resulting image
    cv2.imshow("Longest Combined Line at Y", output_image)
    cv2.waitKey(0)
    cv2.destroyAllWindows()
    return min_row, max_row, lowest_row_index




def find_columns(image:np.matrix,  min_row:int, max_row:int):
    print(f"min_row={min_row} max_row={max_row}")
    if len(image.shape) > 2:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else:
            gray = image.copy()

    # Sum pixel values for each row
    H,W=gray.shape

    sum= np.ones(W)*1000000

    for i in range(W):            
        sum[i]=0
        for j in range(min_row,max_row+1):                            
            sum[i]+=gray[j][i]


    wmin=W//5
    wmax=(4*W)//5
    
    lowest=wmin+find_lowest_indices(sum[wmin: wmax+1])
    
    val=sum[lowest]

    lines={}
    for i in range(wmin,wmax+1):
        if sum[i]<1.5*val:
            lines[i]=sum[i]

    output_image = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)

    for i in lines.keys():        
        cv2.line(output_image, (i, 0), (i, H), (0, 255, 0), 2)
    
    

    # Show the resulting image
    cv2.imshow("Columns with Minimum Separation", output_image)
    cv2.waitKey(0)
    cv2.destroyAllWindows()



if __name__ == "__main__":
    data_list=[]
    for i in range(ord('A'), ord('A') + 10):  # Generate ASCII codes for 'A' to 'J'
        s = f"123456A{chr(i)}654321"  # Convert ASCII code back to a character
        data_list.append(s)

    combined_image = generate_combined_datamatrix(data_list, output_path="combined_datamatrix.png",space=0.1)
    cv2.imshow("Combined DataMatrix", combined_image)
    cv2.waitKey(0)
    cv2.destroyAllWindows()

    combined_image=cv2.imread("Received Image_screenshot_25.11.2024.png")
    
    min_row, max_row, lowest_row_index= find_line(combined_image)

    clipped=combined_image[min_row:max_row,:]
    cv2.imshow("clipped", clipped)
    cv2.waitKey(0)
    cv2.destroyAllWindows()
    cv2.imwrite("clipped.png",clipped)
    