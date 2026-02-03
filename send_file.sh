#!/bin/bash
TARGET=10.0.30.210
ftp -p -4  -i -n $TARGET <<EOF
user root banana
passive
put $1
bye
EOF


