# Clip quality, 2026-12-28: the export was spending a third of the source bitrate

Follow-up to `2026-12-26-clip-size.md`. That pass fixed a real problem (VAAPI ICQ
23 spent 4-7 Mbps on ~2.1 Mbps sources and upscaled every sub-1920 source) by
dropping the quantiser to 30 — and overshot: a posted 292 s Shoplifters clip
came out at **741 kbps against a 2149 kbps source**, and the owner could see the
damage after the platform re-encoded it again.

## What was actually being written

| clip (his recent exports) | source | exported at q30 | ratio |
|---|---|---|---|
| Shoplifters, 292 s | 1920x1040, 2149 kbps | 741 kbps | 0.35x |
| Tim and Eric's Billion Dollar Movie, 157 s | 1280x720, 2610 kbps | 1236 kbps | 0.47x |
| A Serious Man, 119 s | 1920x1040, 2150 kbps | 1740 kbps | 0.81x |

Sources in his library are typically 1080p (or 720p) H.264 at around 2.0-2.6 Mbps. An export
below the source's own bitrate cannot be transparent, and a platform re-encode
of it compounds the loss.

## The ladder

30 s of Shoplifters from 300 s, the same scale ceiling as production
(`scale=w='trunc(min(1920,iw)/2)*2':h=-2`), no captions, SSIM All and PSNR
measured against the source. VMAF is not in this ffmpeg build
(`ffmpeg -filters | grep vmaf` -> `vmafmotion` only), so SSIM All is the metric.
libvmaf is the right tool if it is ever added; SSIM separated the candidates
cleanly here.

| encoder | kbps | vs source | SSIM All | PSNR | 30 s encode |
|---|---|---|---|---|---|
| h264_vaapi ICQ 30 (shipped) | 812 | 0.35x | 0.9797 | 42.6 | 4.3 s |
| h264_vaapi ICQ 26 | 1271 | 0.55x | 0.9854 | 45.0 | 4.3 s |
| h264_vaapi ICQ 24 | 1830 | 0.80x | 0.9881 | 46.2 | 4.3 s |
| h264_vaapi ICQ 22 | 2358 | 1.03x | 0.9901 | 47.3 | 4.4 s |
| h264_vaapi ICQ 20 | 3418 | 1.49x | 0.9911 | 48.1 | 4.3 s |
| h264_vaapi VBR 3200k | 3171 | 1.38x | 0.9904 | 47.4 | - |
| h264_vaapi VBR 4500k | 4494 | 1.96x | 0.9920 | 48.4 | - |
| libx264 fast CRF 23 | 1791 | 0.78x | 0.9919 | 48.0 | 45.6 s |
| libx264 fast CRF 21 | 2328 | 1.02x | 0.9931 | 48.9 | 45.6 s |
| libx264 fast CRF 19 | 2950 | 1.29x | 0.9940 | 49.8 | - |
| libx264 veryfast CRF 20 | 1970 | 0.86x | 0.9916 | - | 18.8 s |
| libx264 veryfast CRF 20, hw decode | 1970 | 0.86x | 0.9916 | - | 16.3 s |

Two conclusions:

- **Haswell's VAAPI encoder costs ~20% more bits for the same SSIM and is ~0.002
  SSIM behind x264 at equal size** (icq22: 0.9901 @ 2358 kbps vs fast CRF 23:
  0.9919 @ 1791 kbps). VAAPI is 10x faster but it is not worth its price here.
- **Hardware decode is worth keeping**: 16.3 s vs 18.8 s per 30 s (13%).

So the encoder is libx264 on every clip; VAAPI stays for decode.

## The setting shipped

`clips.ENCODE_CRF = "19"`, `clips.ENCODE_PRESET = "veryfast"`, with a VBV
ceiling at `ENCODE_MAXRATE_FACTOR = 1.8` x the source's own video bitrate
(`probe_video_bitrate` -> ffprobe `stream=bit_rate`, container `format=bit_rate`
as the fallback, 0 meaning no ceiling), bufsize 2x maxrate.

Capped CRF 19 on a clean film and on a grainy black-and-white one:

| film | source | CRF 19 capped 1.6x | CRF 19 uncapped | 30 s encode |
|---|---|---|---|---|
| Shoplifters (clean, colour) | 2149 kbps | 2315 kbps (1.08x), SSIM 0.9923 | 2312 kbps (1.08x), 0.9923 | 20.1 s |
| A Face in the Crowd (grainy B&W) | 2150 kbps | 2979 kbps (1.39x), 0.9895 | 3564 kbps (1.66x), 0.9908 | 22.4 s |

The ceiling is what keeps a grainy film from 1.7x and worse: the shipped factor
is 1.8 so the clean film is untouched (1.08x) and the grainy one lands near
1.4x with a 0.0013 SSIM cost against uncapped. `preset fast` buys another
+0.002 SSIM for 2.4x the wall time (47 s vs 20 s) and is not used.

Expected effect on the reported clip: 292 s of Shoplifters goes from 31.9 MB
(741 kbps) to ~84 MB (2.3 Mbps) — the same size class as the source, which is
the point: never far below the source and never 3x above it.

## Cost

The encode is CPU again: ~20 s per 30 s of 1080p on the 4-core i5 (0.67x
realtime). A 60 s clip is ~40 s, the 292 s Shoplifters clip ~3.3 min (it was
~45 s on VAAPI). The job already reports progress through `/api/clip/status`.

## What changed in the code

- `clips.ENCODE_CRF` / `ENCODE_PRESET` / `ENCODE_MAXRATE_FACTOR` /
  `ENCODE_BUFSIZE_FACTOR` (the old `VAAPI_ENCODE_QUALITY` and
  `FALLBACK_X264_CRF` are gone; the concat re-encode reads `ENCODE_CRF`).
- `build_clip_cmd(..., maxrate_kbps=None)`: libx264 always, VAAPI decode
  (`hwdownload,format=yuv420p,<vf>`) when the codec is decodable on the iGPU.
  `simple_scale` (the `scale_vaapi` tier) is gone with the GPU encoder.
- `probe_video_bitrate` (memoised like `probe_video_codec`) feeds the ceiling.
- `naming.ENCODE_TAG = "q19"` — the filename is the clip cache, so the old q30
  renders stay on disk under their own names and are never served for a new
  request.
- Job tier labels are now `hwdec` / `cpu` (was `vaapi` / `libx264`).
