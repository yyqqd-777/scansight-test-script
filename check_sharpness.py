import cv2
import numpy as np
import argparse
import cv2
import numpy as np
import glob
import time
import os

single=True




def calculate_sharpness(image_path):
    # Load the image in grayscale
    image = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)

    if image is None:
        print(f"Error: Could not load image {image_path}.")
        return None, None
    
    # Calculate the Laplacian of the image
    laplacian = cv2.Laplacian(image, cv2.CV_64F)
    laplacian_var = laplacian.var()
    
    # Calculate Sobel edges as an alternative sharpness metric
    sobel_x = cv2.Sobel(image, cv2.CV_64F, 1, 0, ksize=3)
    sobel_y = cv2.Sobel(image, cv2.CV_64F, 0, 1, ksize=3)
    sobel_combined = np.sqrt(sobel_x**2 + sobel_y**2)
    sobel_mean = sobel_combined.mean()

    return laplacian_var, sobel_mean

def get_latest_files(directory, extension="*.pgm"):
    # Get list of files with specified extension, sorted by modification time
    files = sorted(glob.glob(os.path.join(directory, extension)), key=os.path.getmtime)
    return files


def main():
    directory = "./tmp"  # Specify the directory to watch
    capture_dir = "capture-decode-2024-11-06-12-14"  # Subdirectory with images
    path_to_watch = os.path.join(directory, capture_dir)

    print("Monitoring directory for new files...")
    
    try:
        last_checked = None
        while True:
            # Get the latest .pgm files in the directory
            files = get_latest_files(path_to_watch, "*.pgm")
            
            if len(files) < 2:
                print("Not enough files for analysis. Waiting...")
            else:
                # Get the second-latest file
                latest_file = files[-1]
                second_latest_file = files[-2]
                
                if second_latest_file != last_checked:
                    print(f"\nCalculating sharpness for: {second_latest_file}")
                    laplacian_var, sobel_mean = calculate_sharpness(second_latest_file)
                    
                    if laplacian_var is not None and sobel_mean is not None:
                        print(f"Variance of Laplacian (sharpness): {laplacian_var:.2f}")
                        print(f"Mean Sobel Edge Magnitude: {sobel_mean:.2f}")
                    
                    # Update last_checked to the current second-latest file
                    last_checked = second_latest_file
            
            # Check for new files every 2 seconds
            time.sleep(2)

    except KeyboardInterrupt:
        print("\nMonitoring stopped.")

if not single:
    if __name__ == "__main__":
        main()




if single:
    parser = argparse.ArgumentParser(description="Measure image sharpness using Variance of Laplacian and Mean Sobel Edge Magnitude.")
    parser.add_argument("image_path", type=str, help="Path to the image file")

    # Parse the arguments
    args = parser.parse_args()
    image_path = args.image_path  # Get the image path from command line





    image = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)

    if image is None:
        print("Error loading image")
    else:
        # Calculate the Laplacian of the image
        laplacian = cv2.Laplacian(image, cv2.CV_64F)
        laplacian_var = laplacian.var()
        
        # Calculate Sobel edges as an alternative sharpness metric
        sobel_x = cv2.Sobel(image, cv2.CV_64F, 1, 0, ksize=3)
        sobel_y = cv2.Sobel(image, cv2.CV_64F, 0, 1, ksize=3)
        sobel_combined = np.sqrt(sobel_x**2 + sobel_y**2)
        sobel_mean = sobel_combined.mean()

        # Display the sharpness metrics
        print(f"Variance of Laplacian (sharpness): {laplacian_var:.2f}")
        print(f"Mean Sobel Edge Magnitude: {sobel_mean:.2f}")

        # Display the results
        #cv2.imshow("Original Image", image)
        #cv2.imshow("Laplacian", laplacian)
        #cv2.imshow("Sobel Edge Detection", sobel_combined)
        #cv2.waitKey(0)
        #cv2.destroyAllWindows()
