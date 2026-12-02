#!/usr/bin/env bash
# Reproduce the numbers in the README's Measured table and the green-encode fix.
#
#   ./scripts/bench_encode.sh "<file inside /media>" [start_seconds] [duration]
#
# Defaults to a 60s range starting at 10:00 of the film named below, which is
# what the published pair was measured on. Both paths run back to back on the
# same range, so the ratio is one measurement rather than two sessions, and each
# output's mean colour is printed so a green encode cannot hide behind rc=0.
#
# Needs the scenester container running with /dev/dri passed through. Writes
# only inside the container's /tmp/clips.
set -u

SRC="${1:-/media/Movies/After the Storm (2016)/After the Storm (2016) - WEBDL-1080p x264 AAC[JA] [EN+FR+IT+NL+TR] GPRS.mkv}"
START="${2:-600}"
DUR="${3:-60}"
Q="${SCENESTER_VAAPI_QUALITY:-23}"
HERE="$(cd "$(dirname "$0")" && pwd)"

now_ms() { date +%s%3N; }
time_it() {  # time_it <label> <ffmpeg args...>
  local label="$1"; shift
  local t0 t1 rc
  t0=$(now_ms)
  docker exec scenester ffmpeg -hide_banner -v error -y "$@"
  rc=$?
  t1=$(now_ms)
  printf '%-10s rc=%s wall=%sms\n' "$label" "$rc" "$(( t1 - t0 ))"
}

colour() {  # colour <clip name inside /tmp/clips>
  docker exec scenester ffmpeg -hide_banner -v error -y -ss 5 -i "/tmp/clips/$1" \
    -frames:v 1 "/tmp/clips/_frame.png"
  docker cp "$HERE/frame-colour.py" scenester:/tmp/frame-colour.py >/dev/null
  docker exec scenester python /tmp/frame-colour.py /tmp/clips/_frame.png
}

echo "host: $(nproc) cores, load $(cut -d' ' -f1-3 /proc/loadavg)"
echo "source: $SRC"
echo "range: ${START}s + ${DUR}s"
echo

# Tier 1: decode, scale and encode all stay on the GPU.
time_it vaapi -init_hw_device vaapi=va:/dev/dri/renderD128 -filter_hw_device va \
  -hwaccel vaapi -hwaccel_output_format vaapi \
  -ss "$START" -t "$DUR" -i "$SRC" -vf scale_vaapi=1920:-2 \
  -c:v h264_vaapi -global_quality "$Q" \
  -c:a aac -b:a 128k -map 0:v:0 -map 0:a:0 -map_chapters -1 \
  -movflags +faststart -f mp4 /tmp/clips/_bench_vaapi.mp4

# Fallback tier: same range, CPU encode.
time_it libx264 -ss "$START" -t "$DUR" -i "$SRC" -vf scale=1920:-2 \
  -c:v libx264 -preset fast -crf 20 -pix_fmt yuv420p \
  -c:a aac -b:a 128k -map 0:v:0 -map 0:a:0 -map_chapters -1 \
  -movflags +faststart -f mp4 /tmp/clips/_bench_cpu.mp4

echo
for f in _bench_vaapi.mp4 _bench_cpu.mp4; do
  printf '%-18s duration=' "$f"
  docker exec scenester ffprobe -v error -show_entries format=duration -of csv=p=0 "/tmp/clips/$f"
done

echo
echo "mean colour of one frame per tier (a green encode reads R=0 G~200 B=0):"
printf '%-18s ' vaapi;   colour _bench_vaapi.mp4
printf '%-18s ' libx264; colour _bench_cpu.mp4

# The tier-2 path (CPU filters between two GPU round trips) is what came out
# green on i965. Same source, same range, one word different in the filter
# chain: format=nv12 is a no-op on an already-NV12 surface, format=yuv420p
# forces a real swscale conversion that repairs it.
echo
echo "caption path, 10s, both filter chains:"
time_it broken -init_hw_device vaapi=va:/dev/dri/renderD128 -filter_hw_device va \
  -hwaccel vaapi -hwaccel_output_format vaapi \
  -ss "$START" -t 10 -i "$SRC" \
  -vf "hwdownload,format=nv12,scale=1920:-2,format=nv12,hwupload" \
  -c:v h264_vaapi -global_quality "$Q" -an -f mp4 /tmp/clips/_green_broken.mp4
printf '%-18s ' broken; colour _green_broken.mp4

time_it fixed -init_hw_device vaapi=va:/dev/dri/renderD128 -filter_hw_device va \
  -hwaccel vaapi -hwaccel_output_format vaapi \
  -ss "$START" -t 10 -i "$SRC" \
  -vf "hwdownload,format=yuv420p,scale=1920:-2,format=nv12,hwupload" \
  -c:v h264_vaapi -global_quality "$Q" -an -f mp4 /tmp/clips/_green_fixed.mp4
printf '%-18s ' fixed; colour _green_fixed.mp4
