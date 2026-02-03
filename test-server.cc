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

#include <zmq.h>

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
#include "test_protocol.pb.h"

using hc_datamatrix::CameraSingle;
using hc_datamatrix::DataMatrix;
using hc_datamatrix::DatamatrixDecodeResult;
using hc_datamatrix::Image;
using hc_datamatrix::Novatek;
using hc_datamatrix::SetNotRealTimePriority;
using hc_datamatrix::SetRealTimePriority;

inline uint64_t time_since_boot_us() {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return static_cast<long long>(ts.tv_sec) * 1000000LL + ts.tv_nsec / 1000;
}

enum class Mode { MAIN,
                  CAPTURE_AND_DECODE,
                  DECODE };

// Atomic flag to indicate if the loop should continue running
std::atomic<bool> keepRunning(true);

void signalHandler(int signum) {
  std::cout << "Interrupt signal (" << signum << ") received.\n";
  // Set the flag to false to exit the loop
  keepRunning = false;
}


extern "C" void log_printf(int priority, const char *format, ...)
{

    va_list ap;

    va_start(ap, format);
    vsyslog(priority, format, ap);
    va_end(ap);
}


void setImageData(imaging::Image* image_pb, const Image& img) {
  image_pb->set_width(img.Width());
  image_pb->set_height(img.Height());
  image_pb->set_data(std::string(reinterpret_cast<const char*>(img.GetDataConst()), img.GetSizeOfData()));
}

void setCodeReadingData(imaging::CodeReading* reading_pb, const DataMatrix::CodeReading& reading) {
  // Basic data
  reading_pb->set_frame_count(reading.frame_count);
  reading_pb->set_frame_aq_time_ms(reading.frame_aq_time_ms);
  reading_pb->set_angle(reading.angle);
  reading_pb->set_angle_fine(reading.angle_fine);
  reading_pb->set_data(reading.data);
  reading_pb->set_valid(reading.valid);
  reading_pb->set_coords_found(reading.coords_found);
  reading_pb->set_convolution_max(reading.convolution_max);
  reading_pb->set_convolution_min(reading.convolution_min);

  for (unsigned int i = 0; i < 4; i++) {
    auto* proto_point = reading_pb->add_dm_corners();
    proto_point->set_x(reading.dm_corners[i].x);
    proto_point->set_y(reading.dm_corners[i].y);
  }

  // Points conversion
  auto* datamatrix_pos_pb = reading_pb->mutable_datamatrix_pos();
  datamatrix_pos_pb->set_x(reading.datamatrix_pos.x);
  datamatrix_pos_pb->set_y(reading.datamatrix_pos.y);

  auto* datamatrix_pos_mm10_pb = reading_pb->mutable_datamatrix_pos_mm10();
  datamatrix_pos_mm10_pb->set_x(reading.datamatrix_pos_mm10.x);
  datamatrix_pos_mm10_pb->set_y(reading.datamatrix_pos_mm10.y);

  auto* center_pb = reading_pb->mutable_center();
  center_pb->set_x(reading.center.x);
  center_pb->set_y(reading.center.y);

  auto* size_pb = reading_pb->mutable_size();
  size_pb->set_x(reading.size.x);
  size_pb->set_y(reading.size.y);

  auto* crop_corner_pb = reading_pb->mutable_crop_corner();
  crop_corner_pb->set_x(reading.crop_corner.x);
  crop_corner_pb->set_y(reading.crop_corner.y);

  auto* crop_size_pb = reading_pb->mutable_crop_size();
  crop_size_pb->set_x(reading.crop_size.x);
  crop_size_pb->set_y(reading.crop_size.y);

  // Cluster data
  for (const auto& cluster : reading.clusters) {
    for (const auto& point : cluster) {
      auto* p = reading_pb->add_clusters();
      p->set_x(point.x);
      p->set_y(point.y);
    }
  }

  // Datamatrix clusters
  for (const auto& point : reading.datamatrix_cluster) {
    auto* p = reading_pb->add_datamatrix_cluster();
    p->set_x(point.x);
    p->set_y(point.y);
  }

  // Coordinate points
  for (const auto& point : reading.coords) {
    auto* p = reading_pb->add_coords();
    p->set_x(point.x);
    p->set_y(point.y);
  }

  // Time usage information
  auto* times_pb = reading_pb->mutable_times();
  times_pb->set_total(reading.times.total);
  times_pb->set_resize(reading.times.resize);
  times_pb->set_convolve(reading.times.convolve);
  times_pb->set_find_coords(reading.times.find_coords);
  times_pb->set_find_clusters(reading.times.find_clusters);
  times_pb->set_find_center(reading.times.find_center);
  times_pb->set_crop_and_blur(reading.times.crop_and_blur);
  times_pb->set_zxing(reading.times.zxing);
  times_pb->set_fill_result(reading.times.fill_result);
}

// Helper function to convert protobuf Image to Image class
void setImageFromProto(Image& img, const imaging::Image& img_pb) {
  img.SetSize(img_pb.width(), img_pb.height());
  const std::string& data = img_pb.data();
  std::memcpy(img.GetData(), data.c_str(), data.size());
}

void handleCaptureAndDecodeStart(imaging::CommandResponseBasic& response, int exposure) {
  response.set_success(true);
  response.set_message("Capture and decode process started successfully.");
}

void handleTiming_raw(CameraSingle* camera, DataMatrix* dm, unsigned int nFrames, unsigned int convolution_threshold, imaging::CommandResponseBasic& response) {
  Image capturedImage;
  capturedImage.SetSize(camera->GetOutputWidth(), camera->GetOutputHeight());
  uint64_t frame_count;
  uint64_t capture_time_us;
  dm->SetDebug(false);
  dm->SetThreshold(convolution_threshold);
  unsigned int timeout_us = 0;
  SetRealTimePriority();

  unsigned int decoded = 0;
  uint64_t tacc = 0;
  uint64_t tmax = 0;

  for (unsigned int frame = 0; keepRunning && frame < 300; frame++) {
    usleep(1);
    camera->GetFrame(capturedImage.GetData(), &frame_count, &capture_time_us);
    dm->ExtractDatamatrixCode(capturedImage, frame_count, capture_time_us, timeout_us);
  }

  int timer_fd;
  struct itimerspec timer_spec;
  uint64_t expirations;

  timer_fd = timerfd_create(CLOCK_MONOTONIC, 0);
  if (timer_fd == -1) {
    perror("timerfd_create");
    exit(EXIT_FAILURE);
  }

  // Configure the timer to expire every 10 ms
  memset(&timer_spec, 0, sizeof(timer_spec));
  timer_spec.it_interval.tv_sec = 0;
  timer_spec.it_interval.tv_nsec = 10 * 1000000;  // 10 ms in nanoseconds
  timer_spec.it_value.tv_sec = 0;
  timer_spec.it_value.tv_nsec = 10 * 1000000;  // Initial expiration in nanoseconds

  if (timerfd_settime(timer_fd, 0, &timer_spec, NULL) == -1) {
    perror("timerfd_settime");
    close(timer_fd);
    exit(EXIT_FAILURE);
  }

  uint64_t t0 = time_since_boot_us();

  for (unsigned int frame = 0; keepRunning && frame < nFrames; frame++) {
    uint64_t ta = time_since_boot_us();
    camera->GetFrame(capturedImage.GetData(), &frame_count, &capture_time_us);
    dm->ExtractDatamatrixCode(capturedImage, frame_count, capture_time_us, timeout_us);
    auto& last_decoding = dm->GetLastCode();
    if (last_decoding.valid) {
      decoded++;
    }
    uint64_t tb = time_since_boot_us() - ta;
    if (tb > tmax) {
      tmax = tb;
    }

    // Wait for the timer to expire
    ssize_t s = read(timer_fd, &expirations, sizeof(expirations));
    if (s != sizeof(expirations)) {
      perror("read");
      close(timer_fd);
      exit(EXIT_FAILURE);
    }

    // Optionally handle overruns
    if (expirations > 1) {
      printf("Missed %llu periods\n", (unsigned long long)(expirations - 1));
    }
  }

  close(timer_fd);

  tacc = time_since_boot_us() - t0;
  SetNotRealTimePriority();
  double average = 0;
  if (nFrames > 0) {
    average = static_cast<double>(tacc) / nFrames;
  }

  printf("\n===================================== \n");
  printf("CAPTURE TIMES: \n");
  printf("    Mean time: %.1f ms\n", average / 1000.0);
  printf("    Max time: %.1f ms\n", tmax / 1000.0);

  printf("Frames: %u Decoded: %u Failed: %u (%.1f%%)\n",
         nFrames, decoded,
         nFrames - decoded, (nFrames - decoded) * 100.0 / nFrames);
  printf("\n===================================== \n\n");
}

void handleTiming(CameraSingle* camera, DataMatrix* dm, unsigned int nFrames, unsigned int convolution_threshold, imaging::CommandResponseBasic& response) {
  Image capturedImage;
  capturedImage.SetSize(camera->GetOutputWidth(), camera->GetOutputHeight());
  uint64_t frame_count;
  uint64_t capture_time_us;
  handleTiming_raw(camera, dm, nFrames, convolution_threshold, response);
  dm->SetDebug(false);
  dm->SetThreshold(convolution_threshold);
  unsigned int timeout_us = 0;
  SetRealTimePriority();

  uint64_t tacc = 0;
  uint64_t tacc_square = 0;
  uint64_t tmax = 0;
  uint64_t timage = 0;
  uint64_t timage_max = 0;
  std::vector<uint64_t> hist;
  unsigned int decoded = 0;

  for (unsigned int frame = 0; keepRunning && frame < 300; frame++) {
    usleep(1);
    camera->GetFrame(capturedImage.GetData(), &frame_count, &capture_time_us);
    dm->ExtractDatamatrixCode(capturedImage, frame_count, capture_time_us,  timeout_us);
  }

  int timer_fd;
  struct itimerspec timer_spec;
  uint64_t expirations;

  timer_fd = timerfd_create(CLOCK_MONOTONIC, 0);
  if (timer_fd == -1) {
    perror("timerfd_create");
    exit(EXIT_FAILURE);
  }

  // Configure the timer to expire every 10 ms
  memset(&timer_spec, 0, sizeof(timer_spec));
  timer_spec.it_interval.tv_sec = 0;
  timer_spec.it_interval.tv_nsec = 10 * 1000000;  // 10 ms in nanoseconds
  timer_spec.it_value.tv_sec = 0;
  timer_spec.it_value.tv_nsec = 10 * 1000000;  // Initial expiration in nanoseconds

  if (timerfd_settime(timer_fd, 0, &timer_spec, NULL) == -1) {
    perror("timerfd_settime");
    close(timer_fd);
    exit(EXIT_FAILURE);
  }

  for (unsigned int frame = 0; keepRunning && frame < nFrames; frame++) {
    // usleep(5000);// sleep, hust to let CPU do something else
    uint64_t t0 = time_since_boot_us();
    uint64_t tia = time_since_boot_us();
    camera->GetFrame(capturedImage.GetData(), &frame_count, &capture_time_us);
    uint64_t this_timage = time_since_boot_us() - tia;
    timage += this_timage;
    if (this_timage > timage_max) {
      timage_max = this_timage;
    }
#warning FIXME
    dm->ExtractDatamatrixCode(capturedImage, frame_count, capture_time_us,  timeout_us);
    auto& last_decoding = dm->GetLastCode();
    if (last_decoding.valid) {
      decoded++;
    }
    uint64_t t1 = time_since_boot_us();
    uint64_t dt = t1 - t0;
    tacc += dt;
    tacc_square += dt * dt;
    if (dt > tmax) {
      tmax = dt;
    }
    auto dt_ms = dt / 1000;
    if (hist.size() < dt_ms + 1) {
      hist.resize(dt_ms + 1, 0);  // Resize vector to dt_ms + 1, initializing new elements to 0
    }
    hist[dt_ms]++;

    // Wait for the timer to expire
    ssize_t s = read(timer_fd, &expirations, sizeof(expirations));
    if (s != sizeof(expirations)) {
      perror("read");
      close(timer_fd);
      exit(EXIT_FAILURE);
    }

    // Optionally handle overruns
    if (expirations > 1) {
      printf("Missed %llu periods\n", (unsigned long long)(expirations - 1));
    }
  }
  SetNotRealTimePriority();
  close(timer_fd);

  double average = 0;
  double stddev = 0;
  if (nFrames > 0) {
    average = static_cast<double>(tacc) / nFrames;
    double variance = (static_cast<double>(tacc_square) / nFrames) - (average * average);
    stddev = std::sqrt(variance);
  }

  // Set the response protobuf message
  response.set_success(true);  // Assuming the operation is always successful
  response.set_nframes(nFrames);
  response.set_nframdesdecoded(decoded);  // Assuming all frames are decoded; adjust as necessary
  response.set_tmax_us(tmax);
  response.set_tmean_us(static_cast<uint32_t>(average));
  response.set_tstd_us(static_cast<uint32_t>(stddev));

  // Add histogram data to the protobuf
  for (auto& count : hist) {
    response.add_thistogram_us(count);
  }

  timage /= nFrames;

  printf("\n===================================== \n");
  printf("TIMES: \n");
  printf("    Maximum: %.1f ms\n", tmax / 1000.0);
  printf("    Mean time: %.1f ms\n", average / 1000.0);
  printf("    StdDev: %.1f ms\n", stddev / 1000.0);
  printf("    timageAvg: %.1f ms\n", timage / 1000.0);
  printf("    timagemax: %.1f ms\n", timage_max / 1000.0);

  // Printing histogram
  for (size_t i = 0; i < hist.size(); ++i) {
    if (hist[i] > 0) {  // Print only non-zero bins
      std::cout << "[" << i << "ms , <" << i + 1 << "ms]: " << hist[i] << std::endl;
    }
  }

  printf("Frames: %u Decoded: %u Failed: %u (%.1f%%)\n",
         nFrames, decoded,
         nFrames - decoded, (nFrames - decoded) * 100.0 / nFrames);
  printf("\n===================================== \n\n");
}

void handleCaptureAndDecodeNext(imaging::CommandResponseFull& response, unsigned int convolution_threshold, bool debug_mode, CameraSingle* camera, DataMatrix* dm) {
  // Capture settings
  Image capturedImage;
  capturedImage.SetSize(camera->GetOutputWidth(), camera->GetOutputHeight());
  uint64_t frame_count;
  uint64_t capture_time_us;
  usleep(1);
  camera->GetFrame(capturedImage.GetData(), &frame_count, &capture_time_us);
  setImageData(response.mutable_debug_images()->mutable_imgcaptured(), capturedImage);

  dm->SetDebug(debug_mode);
  dm->SetThreshold(convolution_threshold);

  unsigned int timeout_us = 0;
  SetRealTimePriority();
#warning FIXME
  dm->ExtractDatamatrixCode(capturedImage, frame_count, capture_time_us,  timeout_us);
  auto& last_decoding = dm->GetLastCode();
  SetNotRealTimePriority();

  // Set the basic response
  setCodeReadingData(response.mutable_last_decoding(), last_decoding);
  setImageData(response.mutable_imgoriginal(), dm->GetImageOriginal());
  // If debug mode is on, add additional debug images
  if (debug_mode) {
    setImageData(response.mutable_debug_images()->mutable_imgoriginal(), dm->GetImageOriginal());
    setImageData(response.mutable_debug_images()->mutable_imgthreshold(), dm->GetImageThreshold());
    setImageData(response.mutable_debug_images()->mutable_imgsmall(), dm->GetImageSmall());
    setImageData(response.mutable_debug_images()->mutable_imgcropped(), dm->GetImageCropped());
  }
}

void handleDecodeStart(const imaging::Image& image_pb, imaging::CommandResponseBasic& response, bool debugMode) {
  response.set_success(true);
  response.set_message("Decode process started successfully.");
}

void printCodeReading(const DataMatrix::CodeReading& reading) {
  printf("Frame Count: %llu\n", reading.frame_count);
  printf("Frame Acquisition Time (ms): %llu\n", reading.frame_aq_time_ms);
  printf("Validity: %s                \n", reading.valid ? "True" : "False");
  printf("Data: %s                        \n", reading.data);
  printf("DataMatrix Position: (%d, %d)                     \n", reading.datamatrix_pos.x, reading.datamatrix_pos.y);
  printf("Angle: %d\n", reading.angle);

  printf("Coordinates Found: %d         \n", reading.coords_found);
  printf("Center of the coords: (%d, %d)           \n", reading.center.x, reading.center.y);
  printf("Size of the coords: (%d, %d)            \n", reading.size.x, reading.size.y);
  printf("Crop Corner: (%d, %d)                \n", reading.crop_corner.x, reading.crop_corner.y);
  printf("Crop Size: (%d, %d)              \n", reading.crop_size.x, reading.crop_size.y);

  printf("Max Conv Value: %d              \n", reading.convolution_max);
  printf("Min Conv Value: %d            \n", reading.convolution_min);

  printf("Number of Clusters: %zu          \n", reading.clusters.size());
  for (size_t i = 0; i < reading.clusters.size(); ++i) {
    printf("  Cluster %zu: %zu points              \n", i + 1, reading.clusters[i].size());
  }
  for (unsigned int i = reading.clusters.size(); i < 5; i++) {
    printf("                                     \n");
  }

  printf("DataMatrix Cluster Points: %zu\n", reading.datamatrix_cluster.size());

  printf("Timing (ms):\n");
  printf("   Total: %.1f ms   \n", reading.times.total / 1000.0);
  printf("   Resize: %.1f ms   \n", reading.times.resize / 1000.0);
  printf("   Convolve: %.1f ms   \n", reading.times.convolve / 1000.0);
  printf("   Find Coordinates: %.1f ms   \n", reading.times.find_coords / 1000.0);
  printf("   Find Clusters: %.1f ms   \n", reading.times.find_clusters / 1000.0);
  printf("   Find Center: %.1f ms  \n", reading.times.find_center / 1000.0);
  printf("   Crop and Blur: %.1f ms  \n", reading.times.crop_and_blur / 1000.0);
  printf("   ZXing: %.1f ms   \n", reading.times.zxing / 1000.0);
  printf("   Fill Result: %.1f ms   \n", reading.times.fill_result / 1000.0);
}

void handleDecodeNext(const imaging::Image& image_pb, imaging::CommandResponseFull& response, unsigned int convolution_threshold, bool debug_mode, DataMatrix* dm) {
  // Convert the protobuf Image to an Image object
  Image decodedImage;
  setImageFromProto(decodedImage, image_pb);
  // Perform the decoding process
  dm->SetDebug(debug_mode);
  dm->SetThreshold(convolution_threshold);

  uint64_t frame_count = 0;
  uint64_t capture_time_us = 0;
  unsigned int timeout_us = 0;
  SetRealTimePriority();
// Assuming DataMatrix extraction modifies the image or uses its
#warning FIXME
  dm->ExtractDatamatrixCode(decodedImage, frame_count, capture_time_us,  timeout_us);
  const auto& last_decoding = dm->GetLastCode();
  SetNotRealTimePriority();

  // Set the basic response
  setCodeReadingData(response.mutable_last_decoding(), last_decoding);

  // If debug mode is on, add additional debug images
  if (debug_mode) {
    setImageData(response.mutable_debug_images()->mutable_imgoriginal(), dm->GetImageOriginal());
    setImageData(response.mutable_debug_images()->mutable_imgthreshold(), dm->GetImageThreshold());
    setImageData(response.mutable_debug_images()->mutable_imgsmall(), dm->GetImageSmall());
    setImageData(response.mutable_debug_images()->mutable_imgcropped(), dm->GetImageCropped());
  }
}

int main(int argc, char* argv[]) {
  LOG_INFO_MSG("hello!");

  const unsigned int image_w = 576;
  const unsigned int image_h = 460;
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
  int led_value = 20;
  if (argc != 2) {
    printf("Usage: %s <LED intensity>\n", argv[0]);
    printf("using default LED intensity = %i\n", led_value);
  } else {
    led_value = atoi(argv[1]);
  }
  signal(SIGINT, signalHandler);
  printf("Press CTRL+C to exit...\n");

  sleep(1);
  CameraSingle camera(&novatek, led_value);  
  camera.Start();  // start already adds 1s for algorithms to stabilize
  camera.SetExposure(250);
  LOG_INFO_MSG("back to test--sever");

  int conv_threshold = 2300;  // this can be changed before each decoding.
  double pixel_threshold = 1.0;
  unsigned int dm_size_mm = 46;  // 23;
  DataMatrix dm( dm_size_mm, image_w, image_h, 105, 72, 60, conv_threshold, pixel_threshold,16);

  imaging::CommandResponseBasic response;
  handleTiming_raw(&camera, &dm, 100, conv_threshold, response);

  void* context = zmq_ctx_new();
  void* responder = zmq_socket(context, ZMQ_REP);  // Use REQ/RESP pattern
  zmq_bind(responder, "tcp://*:5555");

  Mode current_mode = Mode::MAIN;
  bool debug_mode = false;

  while (keepRunning) {
    zmq_msg_t request;
    zmq_msg_init(&request);
    zmq_msg_recv(&request, responder, 0);  // Receive message from the responder socket
    // Get the message data
    size_t msg_size = zmq_msg_size(&request);
    const char* msg_data = reinterpret_cast<const char*>(zmq_msg_data(&request));

    // Parse the CommandRequest
    imaging::CommandRequest cmd_request;
    if (cmd_request.ParseFromArray(msg_data, msg_size)) {
      imaging::CommandResponseBasic cmd_response_basic;
      imaging::CommandResponseFull cmd_response_full;
      bool response_is_basic = true;
      switch (current_mode) {
        case Mode::MAIN:
          LOG_INFO_MSG("case Mode::MAIN");
          switch (cmd_request.command()) {
            case imaging::CommandRequest::CAPTURE_AND_DECODE_START:
              LOG_INFO_MSG("imaging::CommandRequest::CAPTURE_AND_DECODE_START");
              current_mode = Mode::CAPTURE_AND_DECODE;
              handleCaptureAndDecodeStart(cmd_response_basic, cmd_request.exposure());
              break;
            case imaging::CommandRequest::DECODE_START:
              LOG_INFO_MSG("imaging::CommandRequest::DECODE_START");
              current_mode = Mode::DECODE;
              handleDecodeStart(cmd_request.image(), cmd_response_basic, debug_mode);
              break;
            case imaging::CommandRequest::DECODE_DEBUG_ON:
              LOG_INFO_MSG("imaging::CommandRequest::DECODE_DEBUG_ON");
              debug_mode = true;
              cmd_response_basic.set_success(true);
              cmd_response_basic.set_message("Debug mode enabled.");
              break;
            case imaging::CommandRequest::DECODE_DEBUG_OFF:
              LOG_INFO_MSG("imaging::CommandRequest::DECODE_DEBUG_OFF");
              debug_mode = false;
              cmd_response_basic.set_success(true);
              cmd_response_basic.set_message("Debug mode disabled.");
              break;
            case imaging::CommandRequest::TIMING:
              LOG_INFO_MSG("imaging::CommandRequest::TIMING");
              debug_mode = false;
              handleTiming(&camera, &dm, cmd_request.nframes(), cmd_request.threshold(), cmd_response_basic);
              break;

            case imaging::CommandRequest::QUIT:
              LOG_INFO_MSG("Quitting the server.");
              zmq_msg_close(&request);
              zmq_close(responder);  // Close the correct socket
              zmq_ctx_destroy(context);
              return 0;
            default:
              LOG_INFO_MSG("Received undefined command.");
              cmd_response_basic.set_success(false);
              cmd_response_basic.set_message("Received undefined command.");
              break;
          }
          break;
        case Mode::CAPTURE_AND_DECODE:
          switch (cmd_request.command()) {
            case imaging::CommandRequest::CAPTURE_AND_DECODE_NEXT:
              handleCaptureAndDecodeNext(cmd_response_full, cmd_request.threshold(), debug_mode, &camera, &dm);
              response_is_basic = false;
              break;
            case imaging::CommandRequest::CAPTURE_AND_DECODE_STOP:
              current_mode = Mode::MAIN;
              cmd_response_basic.set_success(true);
              cmd_response_basic.set_message("Capture and decode stopped.");
              break;
            default:
              LOG_INFO_MSG("Invalid command for CAPTURE_AND_DECODE mode.");
              cmd_response_basic.set_success(false);
              cmd_response_basic.set_message("Invalid command for CAPTURE_AND_DECODE mode.");
              break;
          }
          break;
        case Mode::DECODE:
          switch (cmd_request.command()) {
            case imaging::CommandRequest::DECODE_NEXT:
              handleDecodeNext(cmd_request.image(), cmd_response_full, cmd_request.threshold(), debug_mode, &dm);
              response_is_basic = false;
              break;
            case imaging::CommandRequest::DECODE_STOP:
              LOG_INFO_MSG("imaging::CommandRequest::DECODE_STOP");
              current_mode = Mode::MAIN;
              cmd_response_basic.set_success(true);
              cmd_response_basic.set_message("Decode stopped.");
              break;
            default:
              LOG_INFO_MSG("Invalid command for DECODE mode.");
              cmd_response_basic.set_success(false);
              cmd_response_basic.set_message("Invalid command for DECODE mode.");
              break;
          }
          break;
      }
      // Serialize and send response
      std::string buffer;
      if (response_is_basic) {
        cmd_response_basic.SerializeToString(&buffer);
      } else {
        cmd_response_full.SerializeToString(&buffer);
      }
      zmq_send(responder, buffer.data(), buffer.size(), 0);  // Send response back to the client
    } else {
      LOG_INFO_MSG("Failed to parse command.");
    }
    zmq_msg_close(&request);
  }

  zmq_close(responder);
  zmq_ctx_destroy(context);
  return 0;
}
