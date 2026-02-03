#!/bin/bash

PYTHON=/usr/local/bin/python3.11
SCRIPT=./continuous_reading_test.py

LOGDIR=./logs
mkdir -p "$LOGDIR"

while true
do
    echo "==================================================" >> "$LOGDIR/run.log"
    echo "[$(date '+%F %T')] script start" >> "$LOGDIR/run.log"

    $PYTHON "$SCRIPT" \
        --interface /dev/cu.usbmodem112101 \
        --node_id 2 \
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
        --target_udp_port 5001 \
        >> "$LOGDIR/stdout.log" 2>> "$LOGDIR/stderr.log"

    echo "[$(date '+%F %T')] script crashed, restart after 3s" >> "$LOGDIR/run.log"
    sleep 3
done
