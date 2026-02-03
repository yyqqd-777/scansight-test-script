/*
Filename: test-server.cc
Date: 2024-07-11
RUNS ON TARGET!!
Description: Works with the test-client.py on the server to run the tests
Tests possible:
   - decode single image: send image to target, decode and show results
   - decode full folder: send each image to target, decode on target and show results (including timing and video)
   - capture and decode: get images and decoding result from target, and show the results (including timing and video), save captured images

Note:   Depends on test_protocol.proto.

Changelog:



*/

#include <atomic>
#include <cmath>
#include <string>
#include <vector>
#include <queue>
#include <syslog.h>
#include <cstring>
#include <stdexcept>
#include <iostream>
#include <stdio.h>
#include <stdlib.h>
#include <fcntl.h>
#include <unistd.h>
#include <signal.h>
#include <cstring>
#include <arpa/inet.h>  // For htonl and ntohl

#include <sys/timerfd.h>  // For timerfd functions

extern "C" {
#include "hdal.h"
#include "vendor_ive.h"
}
#include "logging.h"
#include "novatek.h"
#include "image_novatek.h"
#include "hc_image.h"
#include "hc_decode.h"
#include "hc_capture.h"

#include "scheduling.h"

#define BROADCAST_IP "255.255.255.255"
#define READING_BROADCAST_PORT 2345
#define IMAGE_BROADCAST_PORT 2346
#define BUFFER_SIZE 1024

using hc_datamatrix::CameraSingle;
using hc_datamatrix::DataMatrix;
using hc_datamatrix::DatamatrixDecodeResult;
using hc_datamatrix::Image;
using hc_datamatrix::Novatek;
using hc_datamatrix::Point;
using hc_datamatrix::SetNotRealTimePriority;
using hc_datamatrix::SetRealTimePriority;

inline uint64_t time_since_boot_us() {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return static_cast<long long>(ts.tv_sec) * 1000000LL + ts.tv_nsec / 1000;
}
// Atomic flag to indicate if the loop should continue running
std::atomic<bool> keepRunning(true);

void signalHandler(int signum) {
  std::cout << "Interrupt signal (" << signum << ") received.\n";
  // Set the flag to false to exit the loop
  keepRunning = false;
}

extern "C" void log_printf(int priority, const char* format, ...) {
  va_list ap;

  va_start(ap, format);
  vsyslog(priority, format, ap);
  va_end(ap);
}

size_t serialize(const DataMatrix::CodeReading& reading, char* buffer) {
  size_t offset = 0;

// Helper macro to copy data into buffer
#define COPY_TO_BUFFER(data_ptr, size)          \
  std::memcpy(buffer + offset, data_ptr, size); \
  offset += size;

  uint64_t temp64;
  uint32_t temp32;
  int32_t temp_int32;
  uint8_t utemp8;
  int8_t temp8;
  uint16_t utemp16;
  int16_t temp16;

  // Serialize valid
  utemp8 = (uint8_t)reading.valid;
  COPY_TO_BUFFER(&utemp8, sizeof(utemp8));

  // Serialize angle and angle_fine
  temp_int32 = htonl((int32_t)reading.angle);
  COPY_TO_BUFFER(&temp_int32, sizeof(temp_int32));
  temp_int32 = htonl((int32_t)reading.angle_fine);
  COPY_TO_BUFFER(&temp_int32, sizeof(temp_int32));

  // Serialize Points (datamatrix_pos, datamatrix_pos_mm10, center, size, crop_corner, crop_size)
  const Point* points[] = {
      &reading.datamatrix_pos, &reading.datamatrix_pos_mm10, &reading.center, &reading.size, &reading.crop_corner, &reading.crop_size};
  for (const Point* pt : points) {
    temp_int32 = htonl(pt->x);
    COPY_TO_BUFFER(&temp_int32, sizeof(temp_int32));
    temp_int32 = htonl(pt->y);
    COPY_TO_BUFFER(&temp_int32, sizeof(temp_int32));
  }

  // Serialize dm_corners
  for (int i = 0; i < 4; ++i) {
    temp_int32 = htonl(reading.dm_corners[i].x);
    COPY_TO_BUFFER(&temp_int32, sizeof(temp_int32));
    temp_int32 = htonl(reading.dm_corners[i].y);
    COPY_TO_BUFFER(&temp_int32, sizeof(temp_int32));
  }

  // Serialize data (51 chars)
  COPY_TO_BUFFER(reading.data, sizeof(reading.data));

  // Serialize TimesUs
  temp32 = htonl(reading.times.total);
  COPY_TO_BUFFER(&temp32, sizeof(temp32));
  temp32 = htonl(reading.times.resize);
  COPY_TO_BUFFER(&temp32, sizeof(temp32));
  temp32 = htonl(reading.times.convolve);
  COPY_TO_BUFFER(&temp32, sizeof(temp32));
  temp32 = htonl(reading.times.find_coords);
  COPY_TO_BUFFER(&temp32, sizeof(temp32));
  temp32 = htonl(reading.times.find_clusters);
  COPY_TO_BUFFER(&temp32, sizeof(temp32));
  temp32 = htonl(reading.times.find_center);
  COPY_TO_BUFFER(&temp32, sizeof(temp32));
  temp32 = htonl(reading.times.crop_and_blur);
  COPY_TO_BUFFER(&temp32, sizeof(temp32));
  temp32 = htonl(reading.times.zxing);
  COPY_TO_BUFFER(&temp32, sizeof(temp32));
  temp32 = htonl(reading.times.fill_result);
  COPY_TO_BUFFER(&temp32, sizeof(temp32));

  temp64 = htobe64(reading.frame_aq_time_ms);
  COPY_TO_BUFFER(&temp64, sizeof(temp64));

#undef COPY_TO_BUFFER
  return offset;
}

static void write_to_file(const char* path, const char* value) {
  int fd = open(path, O_WRONLY);
  if (fd == -1) {
    LOG_ERROR_MSG("Error opening file");
    return;
  }

  if (write(fd, value, strlen(value)) == -1) {
    perror("Error writing to file");
    close(fd);
    LOG_ERROR_MSG("Error writing file");
  }
  close(fd);
}

static int led_off() {
  write_to_file("/sys/class/pwm/pwmchip0/pwm3/enable", "0");
  write_to_file("/sys/class/pwm/pwmchip0/unexport", "3");
  return 0;
}

void usage(const char* prog_name) {
  printf("Usage: %s <led_power>\n", prog_name);
  printf("\n");
  printf("Description: This software turns on the LED and the sc130gs, and starts capturing DataMatrix frames. Each reading (valid or not) is broadcast using UDP port 2345.\n");
  printf("For more details on the packet format, refer to the source code.\n");
  printf("Arguments:\n");
  printf("  <led_power>: Optional. Sets the LED power level (default: 22).\n");
  printf("\n");
}

void broadcast_image(int sockfd, std::queue<hc_datamatrix::Image>& image_queue) {
    // Set up the destination address
    struct sockaddr_in destAddr;
    memset(&destAddr, 0, sizeof(destAddr));
    destAddr.sin_family = AF_INET;
    destAddr.sin_port = htons(IMAGE_BROADCAST_PORT);
    destAddr.sin_addr.s_addr = inet_addr(BROADCAST_IP);

    while (!image_queue.empty()) {
        // Access and remove the front element from the queue
        hc_datamatrix::Image image = image_queue.front();
        image_queue.pop();

        // Get image dimensions
        char str_tmp[100];
        sprintf(str_tmp, "%6i", image.Height());
        std::string height = str_tmp;
        sprintf(str_tmp, "%6i", image.Width());
        std::string width = str_tmp;

        // Prepare the data for sending
        size_t image_size = image.Width() * image.Height();
        const unsigned char* raw_image = image.GetDataConst(); // Assuming Image class has Data() method to get raw image data

        size_t bytes_sent = 0;
        while (bytes_sent < image_size) {
            size_t chunk_size = std::min((int)BUFFER_SIZE, (int)(image_size - bytes_sent));
            ssize_t sent = sendto(sockfd, raw_image + bytes_sent, chunk_size, 0, (struct sockaddr*)&destAddr, sizeof(destAddr));
            if (sent < 0) {
                perror("sendto");
                break;
            }
            bytes_sent += sent;
        }
    }
}


int main(int argc, char* argv[]) {
  int broadcastEnable = 1;

  int port = READING_BROADCAST_PORT;
  const char* broadcast_ip = "255.255.255.255";
  LOG_INFO_MSG("hello!");

  const unsigned int image_w = 720;
  const unsigned int image_h = 576;  // 405;
  UINT32 camera_blk_size =
      DBGINFO_BUFSIZE() +
      VDO_RAW_BUFSIZE(VDO_SIZE_W, VDO_SIZE_H, CAP_OUT_FMT) +
      VDO_CA_BUF_SIZE(CA_WIN_NUM_W, CA_WIN_NUM_H) +
      VDO_LA_BUF_SIZE(LA_WIN_NUM_W, LA_WIN_NUM_H);
  int camera_blk_cnt = 2 + CAP_OUT_Q_DEPTH;

  UINT32 ive_block_size = image_w * image_h;
  unsigned int ive_parallel_filters = 2;

  Novatek novatek(image_w, image_h, camera_blk_size, camera_blk_cnt, ive_block_size, ive_parallel_filters);
  Ive ive(&novatek);
  int led_power = 22;
  if (argc != 2) {
    usage(argv[0]);
    printf("Using default LED power = %i\n", led_power);
  } else {
    led_power = atoi(argv[1]);
  }

  signal(SIGINT, signalHandler);
  printf("Broadcasting on USP %i Press CTRL+C to exit...\n", port);

  sleep(1);
  led_off();
  CameraSingle camera(&novatek, led_power);
  camera.Start();  // start already adds 1s for algorithms to stabilize
  camera.SetExposure(250);//250us - quite fast!
  LOG_INFO_MSG("back to test--sever");

  int conv_threshold = 2300;  // this can be changed before each decoding.
  double pixel_threshold = 1.0;
  unsigned int dm_size_mm = 30;  // 23;  // 23;
  DataMatrix dm(dm_size_mm, image_w, image_h, 100, 67, 55, conv_threshold, pixel_threshold);

  bool debug_mode = false;
  LOG_INFO_MSG("Datamatrix dm initialized.");
  Image capturedImage;
  capturedImage.SetSize(camera.GetOutputWidth(), camera.GetOutputHeight());
  uint64_t frame_count;
  uint64_t capture_time_us;
  unsigned int timeout_us = 0;
  const long period_ns = 10000000;      // 10ms in nanoseconds
  const long period_calib_ns = 200000;  // 0.2ms
  struct timespec start_time, end_time, sleep_time;
  long elapsed_ns, remaining_ns;
  
  
  int sockfd = socket(AF_INET, SOCK_DGRAM, 0);
  if (sockfd < 0) {
    perror("socket");
    return 0;
  }

  if (setsockopt(sockfd, SOL_SOCKET, SO_BROADCAST, &broadcastEnable, sizeof(broadcastEnable)) < 0) {
    perror("setsockopt");
    close(sockfd);
    return 0;
  }

 

  // Set up destination address
  struct sockaddr_in destAddr;
  std::memset(&destAddr, 0, sizeof(destAddr));
  destAddr.sin_family = AF_INET;
  destAddr.sin_port = htons(port);
  destAddr.sin_addr.s_addr = inet_addr(broadcast_ip);
  char buffer[1024];  // Adjust size as needed

   SetRealTimePriority();
  while (keepRunning) {
    // Mark the start time of the loop
    clock_gettime(CLOCK_MONOTONIC, &start_time);
    // Perform camera frame capture and datamatrix extraction
    camera.GetFrame(capturedImage.GetData(), &frame_count, &capture_time_us);
    dm.ExtractDatamatrixCode(capturedImage, frame_count, capture_time_us,  timeout_us);

    size_t n_bytes = serialize(dm.GetLastCode(), buffer);
    if (n_bytes >= sizeof(buffer)) {
      LOG_ERROR_MSG_AND_THROW("n_bytes>=sizeof(buffer)");
    }

    ssize_t sent_bytes = sendto(sockfd, buffer, n_bytes, 0, (struct sockaddr*)&destAddr, sizeof(destAddr));
    if (sent_bytes != n_bytes) {
      LOG_ERROR_MSG_AND_THROW("sent_bytes=%i !=n_bytes=%i", (int)sent_bytes, (int)n_bytes);
    }

    // Mark the end time of the processing
    clock_gettime(CLOCK_MONOTONIC, &end_time);
    // Calculate the elapsed time in nanoseconds
    elapsed_ns = (end_time.tv_sec - start_time.tv_sec) * 1000000000L +
                 (end_time.tv_nsec - start_time.tv_nsec);

    // Check how much time is left in the 10ms period
    remaining_ns = period_ns - elapsed_ns - period_calib_ns;

    if (remaining_ns > 0) {
      // Set sleep time to the remaining time
      sleep_time.tv_sec = 0;
      sleep_time.tv_nsec = remaining_ns;
      // Sleep for the remaining time
      clock_nanosleep(CLOCK_MONOTONIC, 0, &sleep_time, NULL);
    } else {
      // If we exceeded the period, log a warning
      LOG_WARNING_MSG("Loop took too long! Elapsed: %ld us", elapsed_ns / 1000);
    }

  }
  close(sockfd);
  //close(image_sockfd);
  return 0;
}
