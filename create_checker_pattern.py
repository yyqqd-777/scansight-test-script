from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
import argparse

def create_checkerboard_pdf(output_file, square_size_cm):
    # Convert the square size from cm to points (1 cm = 28.35 points)
    square_size = square_size_cm * 28.35
    
    # Set up the PDF
    c = canvas.Canvas(output_file, pagesize=A4)
    width, height = A4

    # Draw the checkerboard pattern
    y_position = 0
    row_fill = True  # To alternate rows

    while y_position < height:
        x_position = 0
        fill = row_fill  # Start each row with alternating color

        while x_position < width:
            # Set color based on fill state
            if fill:
                c.setFillColorRGB(0, 0, 0)  # Black square
            else:
                c.setFillColorRGB(1, 1, 1)  # White square
            c.rect(x_position, y_position, square_size, square_size, stroke=0, fill=1)
            
            # Alternate fill for next square
            fill = not fill
            x_position += square_size
        
        # Alternate starting color for next row
        row_fill = not row_fill
        y_position += square_size

    # Save the PDF
    c.showPage()
    c.save()
    print(f"PDF created: {output_file}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate a PDF with a checkerboard pattern.")
    parser.add_argument("output_file", type=str, help="Output PDF file name")
    parser.add_argument(
        "--square_size_cm", type=float, default=1.0,
        help="Size of each square in cm (default is 1.0 cm)"
    )
    args = parser.parse_args()

    create_checkerboard_pdf(args.output_file, args.square_size_cm)
