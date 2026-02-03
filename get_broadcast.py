import socket
import cv2
import numpy as np
import struct
import os
from datetime import datetime


# Configuration
PORT = 1265
BUFFER_SIZE = 1400
IMAGE_WIDTH = 576
IMAGE_HEIGHT = 460
EXPECTED_DATA_SIZE = IMAGE_WIDTH * IMAGE_HEIGHT  # Expected size of the image data in bytes
MARKER = 0xDEADBEEF



def receive_broadcast_single():
    # Create a UDP socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(('', PORT))

    current_sequence = None
    received_data = bytearray()

    image=None
    while True:
        # Receive a packet
        packet, addr = sock.recvfrom(BUFFER_SIZE)

        # Check for header (first 8 bytes: marker + sequence number)
        if len(packet) >= 8:
            marker, sequence = struct.unpack('!II', packet[:8])

            # If the marker matches, we have a new image
            if marker == MARKER:
                # Check if we are receiving a new image sequence
                if sequence != current_sequence:
                    # Display the previous image if it was complete
                    if len(received_data) == EXPECTED_DATA_SIZE:
                        image = np.frombuffer(received_data, dtype=np.uint8).reshape((IMAGE_HEIGHT, IMAGE_WIDTH))
                        break
                    # Reset for the new image
                    current_sequence = sequence
                    received_data = bytearray()
                # Continue receiving data for the current image
                received_data.extend(packet[8:])  # Exclude header
            # Append remaining data if packet has no marker
            else:
                received_data.extend(packet)
    sock.close()
    return image



def receive_broadcast():
    # Create a UDP socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(('', PORT))

    print(f"Listening for broadcast on port {PORT}...")

    # Create directory for saving images if it doesn't exist
    save_dir = "received_images"
    if not os.path.exists(save_dir):
        os.makedirs(save_dir)

    current_sequence = None
    received_data = bytearray()

    while True:
        # Receive a packet
        packet, addr = sock.recvfrom(BUFFER_SIZE)

        # Check for header (first 8 bytes: marker + sequence number)
        if len(packet) >= 8:
            marker, sequence = struct.unpack('!II', packet[:8])

            # If the marker matches, we have a new image
            if marker == MARKER:
                # Check if we are receiving a new image sequence
                if sequence != current_sequence:
                    # Display the previous image if it was complete
                    if len(received_data) == EXPECTED_DATA_SIZE:
                        image = np.frombuffer(received_data, dtype=np.uint8).reshape((IMAGE_HEIGHT, IMAGE_WIDTH))
                        cv2.imshow("Received Image", image)

                        # Save the image with timestamp
                        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                        filename = os.path.join(save_dir, f"image_{timestamp}.bmp")
                        cv2.imwrite(filename, image)
                        print(f"Image saved as: {filename}")

                        if cv2.waitKey(1) & 0xFF == ord('q'):
                            break

                    # Reset for the new image
                    current_sequence = sequence
                    received_data = bytearray()
                    print(f"Receiving new image, sequence {current_sequence}")

                # Continue receiving data for the current image
                received_data.extend(packet[8:])  # Exclude header

            # Append remaining data if packet has no marker
            else:
                received_data.extend(packet)

    cv2.destroyAllWindows()
    sock.close()

if __name__ == "__main__":
    receive_broadcast()
