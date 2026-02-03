import canopen
import time
import argparse
import os
import sys
import threading
import logging
import math
import numpy as np
import statistics
import matplotlib.pyplot as plt
import pickle
from loguru import logger

from shared import AllcanDm, Rail, add_dm_shared_arguments,SYNC_TIME


def get_labels(args):
    filename = "./tmp/label_pos.pkl"
    try:
        with open(filename, "rb") as file:
            dms = pickle.load(file)
    except:

        theta_degrees = 0

        interface = args.interface
        logger.warning(f"interface: {interface}")

        network = canopen.Network()
        network.connect(channel=interface, bustype="socketcan")

        logger.warning(f"will create rail")
        rail = Rail(network)

        dm = AllcanDm(network, args)
        logger.warning(f"will start tpdos")
        dm.start_tpdo_readings(rail)  # start_tpdo_readings(rail)
        logger.warning("tpdos started")
        time.sleep(3)

        data = []
        for i in range(1):
            rail.frame_servo.save_pp_mode_target_velocity(2000)
            rail.frame_move(0)
            rail.frame_servo.save_pp_mode_target_velocity(10)
            dm.node.nmt.state = "OPERATIONAL"
            dm.data = []
            rail.frame_move(2000)
            dm.node.nmt.state = "PRE-OPERATIONAL"
            for d in dm.data:
                data.append(d.copy())
            dm.data = []

        rail.frame_servo.save_pp_mode_target_velocity(2000)
        rail.frame_move(0)

        # Initialize an empty dictionary
        labels = {}

        for reading in data:
            label = reading["label"]
            if label not in labels:
                labels[label] = []
            labels[label].append(reading)

        dms = {}

        theta_rad = math.radians(theta_degrees)  # Convert degrees to radians
        for label in labels:
            # Clockwise Rotation angle in degrees and radians

            label_positions = []
            for reading in labels[label]:
                pos_rail = reading["pos_rail"]
                x_mm = reading["x_mm"]
                y_mm = reading["y_mm"]

                # Adjust x_mm for camera rotation
                x_prime = x_mm * math.cos(theta_rad) + y_mm * math.sin(theta_rad)
                label_position = pos_rail + x_prime
                # print(f"label: {reading['label']} pos_rail={pos_rail} x_mm={x_mm} rail+x={pos_rail+x_mm}" )
                label_positions.append(label_position)

            # Calculate the average label position

            average_label_position = sum(label_positions) / len(label_positions)

            # Calculate the standard deviation
            mean = average_label_position
            variance = sum((lp - mean) ** 2 for lp in label_positions) / len(
                label_positions
            )
            std_dev = math.sqrt(variance)
            logger.info(f"label: {label} mean: {mean:.1f} mm std={std_dev:.1f} mm")
            dms[label] = {}
            dms[label]["pos_rail"] = mean
            dms[label]["label"] = label
            dms[label]["theta"] = theta_degrees

        dms_list = list(dms.values())
        dms_list_sorted = sorted(dms_list, key=lambda x: x["pos_rail"])
        dms = dms_list_sorted

        logger.info(f"Total known labels: {len(dms)}")

        rail.frame_move(0)
        network.disconnect()
        with open(filename, "wb") as file:
            pickle.dump((dms), file)

    return dms


def get_rail_pos(reading, dms):
    dm = None
    for d in dms:
        if d["label"] == reading["label"]:
            dm = d
            break

    if dm is None:
        return None
    pos = dm["pos_rail"] - reading["x_mm"]
    return pos



def get_closest_label_neighbor(labels, label):
    current_pos = label['pos_rail']
    closest_distance = float('inf')
    closest_label = None

    for other_label in labels:
        if other_label == label:
            continue  # Skip the same label

        other_pos = other_label['pos_rail']
        distance = abs(current_pos - other_pos)

        if distance < closest_distance:
            closest_distance = distance
            closest_label = other_label

    return closest_label, closest_distance


def get_average_neighbor_distance(labels):
    if not labels:
        return 0  # No labels, return 0
    
    total_distance = 0
    for label in labels:
        _, distance = get_closest_label_neighbor(labels, label)
        total_distance += distance

    average_distance = total_distance / len(labels)
    return average_distance


def main():

    logging.getLogger("canopen").setLevel(logging.WARNING)
    logger.remove()
    logger.add(
        sys.stdout,
        level="INFO",
        filter=lambda record: not record["name"].startswith(("canopen.lss", "cia402")),
    )
    logger.add(
        sys.stdout,
        level="WARNING",
        filter=lambda record: record["name"].startswith(("canopen.lss", "cia402")),
    )

    # File logging
    logger.add(
        "logfile.log",
        level="INFO",  # Change level as needed
        format="{time} {level} {message}",
        rotation="10 MB",  # Rotate log file after 10 MB
        retention="10 days",  # Keep logs for 10 days
        compression="zip",  # Compress rotated logs
    )

    parser = argparse.ArgumentParser(description="LED testing script.")
    add_dm_shared_arguments(parser)
    parser.add_argument("--rail-speed", type=int, required=True, help="1000 to 4000")
    parser.add_argument("--n-loops", type=int, required=True, help="10")

    args = parser.parse_args()

    interface = args.interface
    rail_speed = args.rail_speed
    n_loops = args.n_loops

    logger.info("Start")

    labels = get_labels(args)

    average_distance = get_average_neighbor_distance(labels)

    # Define the threshold for removal
    threshold_distance = 1.2 * average_distance

    # Filter labels
    filtered_labels = []
    for label in labels:
        if label["label"]=="": 
            logger.warning(f"Removed label {label['label']} at pos {label['pos_rail']}")
            continue
        _, distance = get_closest_label_neighbor(labels, label)
        if distance <= threshold_distance:
            filtered_labels.append(label)
            logger.info(f"Added {label['label']} at pos {label['pos_rail']}: distance {distance} within threshold {threshold_distance}")
        else:
            logger.warning(f"Removed {label['label']} at pos {label['pos_rail']}: distance {distance} above threshold {threshold_distance}")

    # Replace the original list with the filtered list
    labels = filtered_labels

    for L in labels:
        print(L)

    max_pos_rail = max(label['pos_rail'] for label in labels)


    try:
        with open("./tmp/dm_readings.pk", "rb") as file:
            loaded_data = pickle.load(file)
            data = loaded_data['data']
            first_data = loaded_data['first_data']
        logger.error("Read file failed!")
    except:

        network = canopen.Network()
        network.connect(channel=interface, bustype="socketcan")
        rail = Rail(network)
        rail.frame_servo.save_pp_mode_target_velocity(2000)
        dm = AllcanDm(network, args)


        
        # 2024-12-07 20:53:30.537 | ERROR    | __main__:main:280 - Label not found at pos_rail: 1863.7 mm  label: 
        # 2024-12-07 20:53:30.539 | ERROR    | __main__:main:280 - Label not found at pos_rail: 1871.7 mm  label: 
        # rail.frame_servo.save_pp_mode_target_velocity(2000)
        # rail.frame_move(1863.7)
        # time.sleep(10000)


        logger.warning(f"will start tpdos")
        dm.start_tpdo_readings(rail)  # start_tpdo_readings(rail)
        logger.warning("tpdos started")

        time.sleep(4)

        data = []
        first_data = None
        bad_cnt=0

        # for vel in range(200,4000+1,200):
        vel = rail_speed
        n = args.n_loops 
        for k in range(n):        
            rail.frame_servo.save_pp_mode_target_velocity(2000)
            rail.frame_move(0)
            rail.frame_servo.save_pp_mode_target_velocity(vel)

            dm.node.nmt.state = "OPERATIONAL"
            dm.data = []
            rail.frame_move(max_pos_rail)
            dm.node.nmt.state = "PRE-OPERATIONAL"
            for d in dm.data:
                data.append(d.copy())
                if d["label"]=="":
                    bad_cnt+=1
            dm.data = []
            if first_data == None:
                first_data = data.copy()
            logger.info(f"{k}/{n} => Collecting data for vel={vel} mm/s -- total points so far: {len(data)} bad readings: {bad_cnt}")
            
        rail.frame_servo.save_pp_mode_target_velocity(2000)
        rail.frame_move(0)
        with open("./tmp/dm_readings.pk", "wb") as file:
            pickle.dump({'data': data, 'first_data': first_data}, file)


    bad_status = 0
    for d in data:
        if d["status"] != 0:
            bad_status += 1
        p = get_rail_pos(d, labels)
        if type(p) is float:
            v = d["vel_rail"]
            age_s = d["age_ms"] / 1000.0
            e = p - d["pos_rail"] + age_s * v
            m = p + age_s * v
            comp_time = d["computation_time_ms"]
            logger.info(
                f"pos_rail: - {d['pos_rail']:.1f} mm  label: {d['label']} vel: {d['vel_rail']:.1f} mm/s  ,  raw measure: {p:.1f} mm  speed-corrected measure: {m:.1f} mm error={e:.1f} mm delay: {(age_s*1000):.0f} ms computation time:{comp_time} ms"
            )
        else:
            logger.error(
                f"Label not found at pos_rail: {d['pos_rail']:.1f} mm  label: {d['label']}"
            )
    logger.info(f"Total points: {len(data)} - failed to read: {bad_status}")

    
    
    
    errors = []
    velocities = []
    displacement_10ms = []
    displacement_20ms = []
    delays = []
    dts = []
    computation_time_ms = []

    last_t = 0
    for d in data:
        if d["t0"] - last_t > 0.5:  # firs point or we are going back to origin
            last_t = d["t0"]
            continue

        dt = d["t0"] - last_t
        last_t = d["t0"]

        if d["status"] != 0:
            continue

        dts.append(dt * 1000)
        computation_time_ms.append(d["computation_time_ms"])
        p = get_rail_pos(d, labels)
        if isinstance(p, float):
            v = d["vel_rail"]
            age_s = d["age_ms"] / 1000.0
            e = p - d["pos_rail"] + age_s * v
            errors.append(abs(e))
            velocities.append(v)
            displacement_10ms.append(v * SYNC_TIME)
            displacement_20ms.append(v * 2*SYNC_TIME)
            delays.append(age_s * 1000)
        else:
            print(
                f"Label not found at pos_rail: {d['pos_rail']:.1f} mm  label: {d['label']}"
            )
    # logger.info(f"Average Delay {int(k*1000)} ms")

    # Plot error vs speed
    plt.figure(figsize=(8, 6))
    plt.scatter(velocities, errors, color="blue", label="Error vs Speed", s=3)
    plt.plot(
        velocities,
        displacement_10ms,
        color="green",
        label="Displacement in 10 ms",
        linestyle="--",
    )
    plt.plot(
        velocities,
        displacement_20ms,
        color="red",
        label="Displacement in 20 ms",
        linestyle="--",
    )

    plt.title("Error vs Speed")
    plt.xlabel("Speed (mm/s)")
    plt.ylabel("Error (mm)")
    plt.grid(True)
    plt.legend()

    # Save plot as PNG
    plt.savefig("error_vs_speed.png", format="png", dpi=300)
    plt.close()  # Close the plot to release memory

    plt.figure(figsize=(8, 6))
    plt.scatter(velocities, delays, color="blue", label="Delay vs Speed", s=3)

    plt.title("Delay vs Speed")
    plt.xlabel("Speed (mm/s)")
    plt.ylabel("Delay (ms)")
    plt.grid(True)
    plt.legend()

    # Save plot as PNG
    plt.savefig("delay_vs_speed.png", format="png", dpi=300)
    plt.close()  # Close the plot to release memory

    plt.figure(figsize=(8, 6))
    plt.scatter(delays, errors, color="blue", label="Delay vs Error", s=3)

    plt.title("Delay vs Error (age-corrected)")
    plt.xlabel("Delay (ms)")
    plt.ylabel("Error (mm)")
    plt.grid(True)
    plt.legend()

    # Save plot as PNG
    plt.savefig("delay_vs_error.png", format="png", dpi=300)
    plt.close()  # Close the plot to release memory

    min_val = int(np.floor(min(delays)))  # Start at the smallest integer <= min(data)
    max_val = int(np.ceil(max(delays)))  # End at the largest integer >= max(data)
    bin_edges = np.arange(min_val - 0.5, max_val + 1 + 0.5, 1)  # Step of 1 unit

    plt.figure(figsize=(8, 6))
    counts, bins, patches = plt.hist(
        delays, bins=bin_edges, color="blue", edgecolor="black", alpha=0.7
    )
    plt.title("Histogram of Delays")
    plt.xlabel("Delay (ms)")
    plt.ylabel("Frequency")
    plt.grid(True, linestyle="--", alpha=0.7)
    # Save the histogram as PNG
    plt.savefig("delay_histogram.png", format="png", dpi=300)
    plt.close()  # Close the plot to release memory

    min_val = int(np.floor(min(dts)))  # Start at the smallest integer <= min(data)
    max_val = int(np.ceil(max(dts)))  # End at the largest integer >= max(data)
    bin_edges = np.arange(min_val - 0.5, max_val + 1 + 0.5, 1)  # Step of 1 unit

    plt.figure(figsize=(8, 6))
    counts, bins, patches = plt.hist(
        delays, bins=bin_edges, color="blue", edgecolor="black", alpha=0.7
    )
    plt.title("Time between TPDOs")
    plt.xlabel("Time difference (ms)")
    plt.ylabel("Frequency")
    plt.grid(True, linestyle="--", alpha=0.7)
    # Save the histogram as PNG
    plt.savefig("tpdo_histogram.png", format="png", dpi=300)
    plt.close()  # Close the plot to release memory

    plt.figure(figsize=(8, 6))
    counts, bins, patches = plt.hist(
        computation_time_ms, bins=bin_edges, color="blue", edgecolor="black", alpha=0.7
    )
    plt.title("Image Acquisition + Processing Time")
    plt.xlabel("Image Acquisition + Processing Time (ms)")
    plt.ylabel("Frequency")
    plt.grid(True, linestyle="--", alpha=0.7)
    # Save the histogram as PNG
    plt.savefig("computation_time_histogram.png", format="png", dpi=300)
    plt.close()  # Close the plot to release memory

    
    plt.figure(figsize=(8, 6))
    counts, bins, patches = plt.hist(errors, color="blue", edgecolor="black", alpha=0.7)
    plt.title("Errors")
    plt.xlabel("Error (mm)")
    plt.ylabel("Frequency")
    plt.grid(True, linestyle="--", alpha=0.7)
    # Save the histogram as PNG
    plt.savefig("error_histogram.png", format="png", dpi=300)
    plt.close()  # Close the plot to release memory


    errors_np = np.array(errors)  # Array of error values
    velocities_np = np.array(velocities)  # Array of corresponding velocities

    # Define speed ranges and filter data accordingly
    velocities_ranges = {
        "Speed < 100 mm/s": velocities_np < 100,
        "Speed 100-500 mm/s": (velocities_np >= 100) & (velocities_np < 500),
        "Speed 500-3000 mm/s": (velocities_np >= 500) & (velocities_np < 3000),
        "Speed > 3000 mm/s": velocities_np > 3000,
    }

    # Create a figure with 4 subplots
    fig1, axes = plt.subplots(2, 2, figsize=(12, 10))
    axes = axes.ravel()  # Flatten the axes array for easier indexing

    # Plot histograms for each speed range
    for i, (title, condition) in enumerate(velocities_ranges.items()):
        filtered_errors = errors_np[condition]  # Filter errors based on the condition
        axes[i].hist(filtered_errors, color="blue", edgecolor="black", alpha=0.7)
        axes[i].set_title(title)
        axes[i].set_xlabel("Error (mm)")
        axes[i].set_ylabel("Frequency")
        axes[i].grid(True, linestyle="--", alpha=0.7)

    # Adjust layout to prevent overlap
    plt.tight_layout()

    # Save the figure as PNG
    plt.savefig("error_histogram_by_speed.png", format="png", dpi=300)


    # Compute autocorrelation
    autocorr = np.correlate(errors, errors, mode='full')
    autocorr = autocorr[autocorr.size // 2:]  # Keep only the second half

    # Calculate lag times (in ms)
    sample_interval_ms = SYNC_TIME*1000  # Sampling time in milliseconds
    lags = np.arange(len(autocorr)) * sample_interval_ms

    # Plot the autocorrelation with lag in milliseconds
    plt.figure(figsize=(8, 6))
    plt.plot(lags, autocorr, label="Autocorrelation")
    plt.title("Autocorrelation of Errors")
    plt.xlabel("Lag (ms)")
    plt.ylabel("Autocorrelation")
    plt.grid(True, linestyle="--", alpha=0.7)
    plt.tight_layout()
    plt.savefig("error_autocorrelation.png", format="png", dpi=300)
    try:
        plt.show()
    except:
        pass


    t = []
    v = []
    p = []
    t0 = (first_data[0]["t0"] + first_data[0]["tf"]) / 2
    for d in first_data:
        t.append((d["t0"] + d["tf"]) / 2 - t0)
        v.append(d["vel_rail"])
        p.append(d["pos_rail"])

    plt.figure(figsize=(8, 6))
    plt.scatter(t, p, color="blue", s=3)

    plt.title("Position Profile")
    plt.xlabel("t (s)")
    plt.ylabel("Pos (mm)")
    plt.grid(True)
    plt.legend()

    # Save plot as PNG
    plt.savefig("p_x_t.png", format="png", dpi=300)
    plt.close()  # Close the plot to release memory

    plt.figure(figsize=(8, 6))
    plt.scatter(t, v, color="blue", s=3)
    plt.title("Velocity Profile")
    plt.xlabel("t (s)")
    plt.ylabel("Vel (mm/s)")
    plt.grid(True)
    plt.legend()

    # Save plot as PNG
    plt.savefig("v_x_t.png", format="png", dpi=300)
    plt.close()  # Close the plot to release memory

    plt.figure(figsize=(8, 6))
    plt.scatter(p, v, color="blue", s=3)
    plt.title("Velocity x Position Profile")
    plt.xlabel("Pos (mm)")
    plt.ylabel("Vel (mm/s)")
    plt.grid(True)
    plt.legend()

    # Save plot as PNG
    plt.savefig("v_x_p.png", format="png", dpi=300)
    plt.close()  # Close the plot to release memory

    return


if __name__ == "__main__":
    main()
    # Check which threads are still running
    active_threads = threading.enumerate()
    print(f"Active threads: {[t.name for t in active_threads]}")
    os._exit(0)
