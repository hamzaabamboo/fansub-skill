#!/bin/sh
# Draw the example's media: a moving test picture with a tone (ep_01) and a tone alone (ep_02).
# usage: ./make_media.sh
cd "$(dirname "$0")" && mkdir -p media
ffmpeg -v error -y -f lavfi -i testsrc2=size=960x720:rate=30:duration=40 -f lavfi -i "sine=frequency=330:duration=40" \
  -c:v libx264 -preset veryfast -crf 28 -pix_fmt yuv420p -c:a aac media/ep_01.mp4
ffmpeg -v error -y -f lavfi -i "sine=frequency=220:duration=30" -c:a aac media/ep_02.m4a
ffmpeg -v error -y -f lavfi -i "gradients=size=1280x720:c0=0x224466:c1=0xcc8844:duration=1" -frames:v 1 media/ep_02.png
