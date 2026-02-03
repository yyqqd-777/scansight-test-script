#include "argparse.hpp"
#include <chrono>
#include <cstdint> // For uint64_t
#include <cstdlib> // For std::stoi
#include <cstring>
#include <ctime> // For nanosleep
#include <errno.h>
#include <fcntl.h>
#include <iostream>
#include <linux/can.h>
#include <linux/can/raw.h>
#include <net/if.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>

// sudo ip link set can0 txqueuelen 1000
// gcc -o output/send_can_pc tests/send_can.cc -lsocketcan -lstdc++
// arm-linux-gcc -std=c++17 -o output/send_can_dm ./tests/send_can.cc
// -L/working/rootfs_changes/can-utils -lcan -lstdc++

#define CAN_INTERFACE "can0" // Adjust the CAN interface name here
#define FRAME_SIZE_BITS 111  // Each CAN frame size in bits

void delay_us(int n) {
  struct timespec ts;
  ts.tv_sec = 0;         // seconds
  ts.tv_nsec = n * 1000; // microseconds to nanoseconds
  nanosleep(&ts, nullptr);
}

int main(int argc, char *argv[]) {
  int N = 50000; // Default number of frames

  bool is_allcan_dm = true;
#if defined(__arm__) || defined(__aarch64__)
  std::cout << "Running on ARM architecture" << std::endl;
#else
  std::cout << "Running on non-ARM architecture (e.g., x86)" << std::endl;
  is_allcan_dm = false;
#endif

  argparse::ArgumentParser program("CANbus Load Generator");

  program.add_argument("-b", "--limit-bandwidth")
      .help("Limit the bandwidth to 0.686 when executing on notebook / 0.390 "
            "when executing on ALLCAN-DM")
      .implicit_value(true);

  if (!is_allcan_dm) {
    program.add_argument("-s", "--split")
        .help("Split the bandwidth between cobid=2 and cobid=3")
        .implicit_value(true);
  }

  try {
    program.parse_args(argc, argv);
  } catch (const std::exception &err) {
    std::cerr << "Error: " << err.what() << std::endl;
    std::cerr << program; // Show the help message
    return 1;
  }

  bool split = false;
  // Check if each flag was specified and retrieve its value
  bool limit_bandwidth = program.is_used("--limit-bandwidth") &&
                         program.get<bool>("--limit-bandwidth");
  if (!is_allcan_dm) {
    bool split = program.is_used("--split") && program.get<bool>("--split");
  }

  if (limit_bandwidth) {
    std::cout << "Bandwidth limiting is enabled." << std::endl;
  } else {
    std::cout
        << "Bandwidth limiting is not set (can enable with --limit-bandwidth)."
        << std::endl;
  }

  if (split) {
    std::cout << "Bandwidth splitting is enabled." << std::endl;
    std::cout << "On ALLCAN-DM, execute: " << std::endl;
    std::cout
        << " - echo 2 > "
           "/sys/devices/platform/f0320000.spi/spi_master/spi1/spi1.0/node_id "
        << std::endl;
    std::cout << " - echo 1 "
                 ">/sys/devices/platform/f0320000.spi/spi_master/spi1/spi1.0/"
                 "filter_on "
              << std::endl;
  } else {
    std::cout << "Bandwidth splitting is not set (can enable with --split)."
              << std::endl;
  }

  std::cout << "Check the packets processed by the kernel using\n  - ip -s "
               "link show can0"
            << std::endl;

  // Step 1: Setup the CAN interface (can0)
  int sockfd = socket(PF_CAN, SOCK_RAW, CAN_RAW);
  if (sockfd < 0) {
    std::cerr << "Failed to open CAN socket." << std::endl;
    return -1;
  }

  struct ifreq ifr;
  strcpy(ifr.ifr_name, CAN_INTERFACE);
  if (ioctl(sockfd, SIOCGIFINDEX, &ifr) < 0) {
    std::cerr << "Failed to get CAN interface index." << std::endl;
    close(sockfd);
    return -1;
  }

  struct sockaddr_can addr;
  addr.can_family = AF_CAN;
  addr.can_ifindex = ifr.ifr_ifindex;

  if (bind(sockfd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
    std::cerr << "Failed to bind CAN socket." << std::endl;
    close(sockfd);
    return -1;
  }

  // Step 2: Create all messages and store them in a list
  struct can_frame frames[N];
  for (int i = 0; i < N; ++i) {
    frames[i].can_id = 0x002;
    frames[i].can_dlc = 8;
    uint64_t value = i; // Store the integer `i` as an 8-byte payload
    memcpy(frames[i].data, &value, sizeof(value));
  }

  // Step 3: Send the messages one by one, blocking if buffer is full
  auto start_time =
      std::chrono::high_resolution_clock::now(); // Start time for transmission
  for (int i = 0; i < N; ++i) {
    while (true) {
      if (split) {
        if (i % 2) {
          frames[i].can_id = 0x003;
        }
      }
      if (limit_bandwidth) {
        if (is_allcan_dm) {
          for (volatile unsigned long int k = 0; k < 10000; k++)
            ; // -- delay on
        } else {
          delay_us(97); //-- delay on notebook
        }
      }
      ssize_t nbytes = write(sockfd, &frames[i], sizeof(struct can_frame));
      if (nbytes == sizeof(struct can_frame)) {
        break; // Successfully sent the message, move to the next
      } else if (nbytes < 0 && errno == EAGAIN) {
        continue;
      } else {
        std::cerr << "Error sending CAN frame: " << strerror(errno)
                  << std::endl;
        std::cerr << "Did you forget to execute the line below?\n  - ip link set can0 txqueuelen 1000"<<std::endl;
        close(sockfd);
        return -1;
      }
    }
  }
  auto end_time =
      std::chrono::high_resolution_clock::now(); // End time for transmission

  // Calculate transmission time
  std::chrono::duration<double> duration = end_time - start_time;
  double seconds = duration.count();

  // Calculate packets per second and bits per second
  double packets_per_second = N / seconds;
  double bits_per_second = packets_per_second * FRAME_SIZE_BITS;

  // Print the results
  std::cout << "Done sending " << N << " frames." << std::endl;
  std::cout << "Time taken: " << seconds << " seconds." << std::endl;
  std::cout << "Packets sent: " << N << std::endl;
  std::cout << "Packets per second: " << packets_per_second << std::endl;
  std::cout << "Mbits per second: " << bits_per_second / 1000000 << std::endl;

  close(sockfd);
  return 0;
}
