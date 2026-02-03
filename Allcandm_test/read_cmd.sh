#!/bin/bash

python3 ./continuous_reading_test.py \
    --interface /dev/cu.usbmodem112101 \
    --node_id 2\
    --eds-filename ALLCAN-DATAMATRIX.eds \
    --threshold 2350 \
    --dm-size-mm 230 \
    --dm-size 12 \
    --nominal_distance 70 \
    --broadcast 1 \
    --ignore-vl53 1 \
    --operation-mode 3 \
    --datamatrix-dense-offset -10 \
    --led 5 \
    --exposure 250 \
    --decode-max-time-ms 10000 \
    --gain 10 \
    --trans_type 3 \
    --udp-data-parser True \
    --target_ip 10.0.64.151 \
    --target_udp_port 5001 | tee test-dm.log

#多设备模式
    # python test.py \
    # --node-ids "5,6,7,8" \
    # --target_ips "192.168.31.152,192.168.31.153,192.168.31.154,192.168.31.155" \
    # --target_udp_ports "5000,5001,5002,5003"