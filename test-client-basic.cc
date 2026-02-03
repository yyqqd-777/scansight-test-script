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
#include <stdarg.h>

#include <iostream>
#include <curl/curl.h>

#include "nlohmann/json.hpp"  // Single-header JSON library

using json = nlohmann::json;


const std::string servo_url = "http://10.0.5.217:8088/frame_move?position=";
//const std::string servo_url = "http://10.0.30.93:8088/frame_move?position=";

// Function to move the servo to a specified position
void move_to(int pos) {
    // Ensure the position is within the valid range (0-2000)
    if (pos < 0 || pos > 2000) {
        std::cerr << "Error: Position must be between 0 and 2000." << std::endl;
        return;
    }

    // Initialize a CURL handle
    CURL* curl;
    CURLcode res;

    // Build the full URL with the position
    std::string full_url = servo_url + std::to_string(pos);

    // Initialize libcurl
    curl_global_init(CURL_GLOBAL_DEFAULT);
    curl = curl_easy_init();

    if (curl) {
        // Set the URL
        curl_easy_setopt(curl, CURLOPT_URL, full_url.c_str());

        // Perform the request, res will get the return code
        res = curl_easy_perform(curl);

        // Check for errors
        if (res != CURLE_OK) {
            std::cerr << "curl_easy_perform() failed: " << curl_easy_strerror(res) << std::endl;
        } else {
            std::cout << "Servo moved to position " << pos << std::endl;
        }

        // Clean up
        curl_easy_cleanup(curl);
    }

    // Cleanup global libcurl resources
    curl_global_cleanup();
}





inline uint64_t time_since_boot_us() {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return static_cast<long long>(ts.tv_sec) * 1000000LL + ts.tv_nsec / 1000;
}



class Point {
 public:
  int32_t x;
  int32_t y;
  bool operator==(const Point& other) const;
  unsigned int DistanceTo(const Point& b) const;
  std::string toString() const;
  // Custom to_json function for Point
  void to_json(json& j, const Point& p) {
    j = json{{"x", p.x}, {"y", p.y}};
  }
};

void to_json(json& j, const Point& p) {
  j = json{{"x", p.x}, {"y", p.y}};
}

struct CodeReading {
  uint64_t frame_count;
  uint64_t frame_aq_time_ms;
  Point datamatrix_pos;
  Point datamatrix_pos_mm10;
  uint32_t d_mm;
  Point center;
  Point size;
  Point crop_corner;
  Point crop_size;
  Point dm_corners[4];
  int32_t angle;
  int32_t angle_fine;
  char data[51];
  bool valid;
  int32_t coords_found;
  int32_t convolution_max;
  int32_t convolution_min;
  std::vector<std::vector<Point>> clusters;
  std::vector<Point> datamatrix_cluster;
  std::vector<Point> coords;

  struct TimesUs {
    uint32_t total;
    uint32_t resize;
    uint32_t convolve;
    uint32_t find_coords;
    uint32_t find_clusters;
    uint32_t find_center;
    uint32_t crop_and_blur;
    uint32_t zxing;
    uint32_t fill_result;
  };
  TimesUs times;
  // Deserialization function
  void deserialize(const char* buffer);
  json to_json() const;
};

// Define to_json for TimesUs
void to_json(json& j, const CodeReading::TimesUs& t) {
  j = json{
      {"total", t.total},
      {"resize", t.resize},
      {"convolve", t.convolve},
      {"find_coords", t.find_coords},
      {"find_clusters", t.find_clusters},
      {"find_center", t.find_center},
      {"crop_and_blur", t.crop_and_blur},
      {"zxing", t.zxing},
      {"fill_result", t.fill_result}};
}

// Define to_json for std::vector<Point>
void to_json(json& j, const std::vector<Point>& points) {
  j = json::array();
  for (const auto& point : points) {
    j.push_back(point);  // Uses the previously defined to_json for Point
  }
}

// Define to_json for CodeReading
json CodeReading::to_json() const {
  return json{
      {"frame_count", frame_count},
      {"frame_aq_time_ms", frame_aq_time_ms},
      {"datamatrix_pos", datamatrix_pos},
      {"datamatrix_pos_mm10", datamatrix_pos_mm10},
      {"d_mm", d_mm},
      {"center", center},
      {"size", size},
      {"crop_corner", crop_corner},
      {"crop_size", crop_size},
      {"dm_corners", {dm_corners[0], dm_corners[1], dm_corners[2], dm_corners[3]}},  // Handle array of Point objects
      {"angle", angle},
      {"angle_fine", angle_fine},
      {"data", std::string(data)},
      {"valid", valid},
      {"coords_found", coords_found},
      {"convolution_max", convolution_max},
      {"convolution_min", convolution_min},
      {"clusters", clusters},
      {"datamatrix_cluster", datamatrix_cluster},
      {"coords", coords},
      {"times", times}  // Uses the to_json for TimesUs
  };
}

void CodeReading::deserialize(const char* buffer) {
  size_t offset = 0;

#define COPY_FROM_BUFFER(data_ptr, size)        \
  std::memcpy(data_ptr, buffer + offset, size); \
  offset += size;

  uint64_t temp64;
  uint32_t temp32;
  int32_t temp_int32;
  uint8_t utemp8;
  int8_t temp8;

  // Deserialize frame_count
  COPY_FROM_BUFFER(&utemp8, sizeof(utemp8));
  valid = utemp8;

  // Deserialize angle and angle_fine
  COPY_FROM_BUFFER(&temp_int32, sizeof(temp_int32));
  angle = ntohl(temp_int32);
  COPY_FROM_BUFFER(&temp_int32, sizeof(temp_int32));
  angle_fine = ntohl(temp_int32);

  // Deserialize Points
  Point* points[] = {
      &datamatrix_pos, &datamatrix_pos_mm10, &center, &size, &crop_corner, &crop_size};
  for (Point* pt : points) {
    COPY_FROM_BUFFER(&temp_int32, sizeof(temp_int32));
    pt->x = ntohl(temp_int32);
    COPY_FROM_BUFFER(&temp_int32, sizeof(temp_int32));
    pt->y = ntohl(temp_int32);
  }

  // Deserialize dm_corners
  for (int i = 0; i < 4; ++i) {
    COPY_FROM_BUFFER(&temp_int32, sizeof(temp_int32));
    dm_corners[i].x = ntohl(temp_int32);
    COPY_FROM_BUFFER(&temp_int32, sizeof(temp_int32));
    dm_corners[i].y = ntohl(temp_int32);
  }
  // Deserialize data
  COPY_FROM_BUFFER(data, sizeof(data));

  // Deserialize TimesUs
  COPY_FROM_BUFFER(&temp32, sizeof(temp32));
  times.total = ntohl(temp32);
  COPY_FROM_BUFFER(&temp32, sizeof(temp32));
  times.resize = ntohl(temp32);
  COPY_FROM_BUFFER(&temp32, sizeof(temp32));
  times.convolve = ntohl(temp32);
  COPY_FROM_BUFFER(&temp32, sizeof(temp32));
  times.find_coords = ntohl(temp32);
  COPY_FROM_BUFFER(&temp32, sizeof(temp32));
  times.find_clusters = ntohl(temp32);
  COPY_FROM_BUFFER(&temp32, sizeof(temp32));
  times.find_center = ntohl(temp32);
  COPY_FROM_BUFFER(&temp32, sizeof(temp32));
  times.crop_and_blur = ntohl(temp32);
  COPY_FROM_BUFFER(&temp32, sizeof(temp32));
  times.zxing = ntohl(temp32);
  COPY_FROM_BUFFER(&temp32, sizeof(temp32));
  times.fill_result = ntohl(temp32);

  COPY_FROM_BUFFER(&temp64, sizeof(temp64));
  frame_aq_time_ms = be64toh(temp64);

#undef COPY_FROM_BUFFER
}


// Atomic flag to indicate if the loop should continue running
std::atomic<bool> keepRunning(true);

void signalHandler(int signum) {
  std::cout << "Interrupt signal (" << signum << ") received.\n";
  // Set the flag to false to exit the loop
  keepRunning = false;
}

extern "C" void LOG(const char* format, ...) {
  va_list ap;

  va_start(ap, format);
  vprintf(format, ap);
  va_end(ap);
}

#define LOG_INFO_MSG LOG

uint64_t last_received_time_us=0;

int main(int argc, char* argv[]) {

  move_to(100);
  sleep(2);
  move_to(1800);
  sleep(2);
  move_to(1000);
  sleep(2);
  move_to(1050);
  
  int port = 2345;

  int sockfd = socket(AF_INET, SOCK_DGRAM, 0);
  if (sockfd < 0) {
    perror("socket");
    return 0;
  }

  LOG_INFO_MSG("hello!");

  // Allow multiple sockets to use the same PORT number
  int reuse = 1;
  if (setsockopt(sockfd, SOL_SOCKET, SO_REUSEADDR, (char*)&reuse, sizeof(reuse)) < 0) {
    perror("setsockopt");
    close(sockfd);
    return 0;
  }

  // Bind to the port
  struct sockaddr_in localAddr;
  std::memset(&localAddr, 0, sizeof(localAddr));
  localAddr.sin_family = AF_INET;
  localAddr.sin_port = htons(port);
  localAddr.sin_addr.s_addr = htonl(INADDR_ANY);  // Listen on all interfaces

  if (bind(sockfd, (struct sockaddr*)&localAddr, sizeof(localAddr)) < 0) {
    perror("bind");
    close(sockfd);
    return 0;
  }

  // Receive data
  char buffer[1024];  // Adjust size as needed
  struct sockaddr_in senderAddr;
  int NREADINGS=1000;
  struct ReadingPoint{
    CodeReading reading;
    uint64_t time_reading;
  };
  ReadingPoint*readings=new ReadingPoint[NREADINGS];

  int cnt = 0;
  while (true) {
    socklen_t senderAddrLen = sizeof(senderAddr);
    ssize_t recv_bytes = recvfrom(sockfd, buffer, sizeof(buffer), 0, (struct sockaddr*)&senderAddr, &senderAddrLen);
    if (recv_bytes < 0) {
      perror("recvfrom");
    } else {
      // std::cout << "Received " << recv_bytes << " bytes from "
      //           << inet_ntoa(senderAddr.sin_addr) << ":" << ntohs(senderAddr.sin_port) << std::endl;
      // Deserialize the data
      uint64_t received_time_us=time_since_boot_us();
      
      readings[cnt].reading.deserialize(buffer);
      readings[cnt].time_reading=received_time_us;

      // json j = reading.to_json();
      // std::cout << j.dump(4) << std::endl;  // Pretty print with 4 spaces


      unsigned int dt=received_time_us-last_received_time_us;      
      cnt++;
      if(cnt>=NREADINGS){
        break;
      }
    }
  }

  for (unsigned int i=1;i<NREADINGS;i++){
      CodeReading &reading=readings[i].reading;      
      unsigned int dt=readings[i].time_reading-readings[i-1].time_reading;
      unsigned int dt_acq=readings[i].reading.frame_aq_time_ms-readings[i-1].reading.frame_aq_time_ms;
      printf("cnt=%i dt=%u t_read=%lu valid=%i angle=%i angle_file=%.2f pos px= (%i,%i) pos mm=(%i,%i) times(us): total=%u crop_and_blur=%u find_coords=%u find_clusters=%u zxing=%u data=%s dt_frame_ack=%u\n",
             i, dt, readings[i].time_reading,
             reading.valid, reading.angle, reading.angle_fine / 100.0,
             reading.datamatrix_pos.x, reading.datamatrix_pos.y,
             reading.datamatrix_pos_mm10.x, reading.datamatrix_pos_mm10.y,
             (unsigned int) reading.times.total,(unsigned int)reading.times.crop_and_blur,
             (unsigned int)reading.times.find_coords,(unsigned int)reading.times.find_clusters,
             (unsigned int)reading.times.zxing ,
             reading.data,
             dt_acq
             );
  }
  delete []readings;

  close(sockfd);
  return 0;
}
