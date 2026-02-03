/*
Filename: test-basic.cc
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



void handleTiming_raw(CameraSingle* camera, DataMatrix* dm, unsigned int nFrames, unsigned int convolution_threshold) {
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

  for (unsigned int frame = 0;  frame < 50; frame++) {
    usleep(1000); // 10ms sleep
    camera->GetFrame(capturedImage.GetData(), &frame_count, &capture_time_us);
    dm->ExtractDatamatrixCode(capturedImage, frame_count, capture_time_us,  timeout_us);
  }

  uint64_t t0 = time_since_boot_us();
  for (unsigned int frame = 0;  frame < nFrames; frame++) {
    uint64_t ta = time_since_boot_us();
    usleep(1); // 1ms sleep
    camera->GetFrame(capturedImage.GetData(), &frame_count, &capture_time_us);
    dm->ExtractDatamatrixCode(capturedImage, frame_count, capture_time_us,  timeout_us);
    auto& last_decoding = dm->GetLastCode();
    if (last_decoding.valid) {
      decoded++;
    }
    uint64_t tb = time_since_boot_us() - ta;
    if (tb > tmax) {
      tmax = tb;
    }
  }
  uint64_t t1 = time_since_boot_us();
  tacc = t1 - t0;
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


int main(int argc, char* argv[]) {
  LOG_INFO_MSG("hello!");

  const unsigned int image_w = 720/2;
  const unsigned int image_h = 576/2;  // 405;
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
  int exposure = 160;
  if (argc != 2) {
    printf("Usage: %s <exposure>\n", argv[0]);
    printf("using default exposure = %i\n", exposure);
  } else {
    exposure = atoi(argv[1]);
  }
  printf("Press CTRL+C to exit...\n");

  sleep(1);
  CameraSingle camera(&novatek, exposure);
  camera.Start();  // start already adds 1s for algorithms to stabilize
  LOG_INFO_MSG("back to test--sever");

  int conv_threshold = atof(argv[1]);//2300;  // this can be changed before each decoding.
  double pixel_threshold = 1.0;
  unsigned int dm_size_mm = 23;
  DataMatrix dm(dm_size_mm, image_w, image_h, 105, 82, 67, conv_threshold, pixel_threshold);

  handleTiming_raw(&camera, &dm, 1000, conv_threshold);


  return 0;
}
