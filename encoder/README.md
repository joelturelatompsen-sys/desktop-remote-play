# Encoder

The current low-delay H.264 encoding command is in `capture/ffmpeg.py`.
Future hardware encoders should be selected by querying the host FFmpeg build
and GPU capabilities instead of assuming an encoder name exists.
