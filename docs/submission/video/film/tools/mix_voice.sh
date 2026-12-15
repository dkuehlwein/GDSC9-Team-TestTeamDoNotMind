#!/bin/sh
# Place the ten voice lines on the film's clock and duck the music under them.
#   sh tools/mix_voice.sh george      -> assets/audio/voice.wav, assets/audio/music-ducked.wav
# Start times (s) are matched to the picture: the 10% count-up, "Here's Fiji" on the circle,
# the chips landing, the checks ticking, the people on the close.
set -eu
cd "$(dirname "$0")/.."
V=${1:-george}
D=assets/voice/$V
STARTS="0.8 8.6 22.6 36.8 51.2 62.6 74.8 86.8 100.6 111.4"

inputs=""; chain=""; i=1
for s in $STARTS; do
  n=$(printf %02d $i)
  ms=$(awk "BEGIN{print int($s*1000)}")
  inputs="$inputs -i $D/line-$n.mp3"
  chain="$chain[$((i-1)):a]aresample=48000,pan=stereo|c0=c0|c1=c0,adelay=${ms}|${ms}[v$i];"
  i=$((i+1))
done
mix=""; for k in 1 2 3 4 5 6 7 8 9 10; do mix="$mix[v$k]"; done

# Voice at -16 LUFS integrated, true peak under -1.5 dB.
ffmpeg -y -loglevel error $inputs -filter_complex \
  "${chain}${mix}amix=inputs=10:normalize=0,apad=whole_dur=120,atrim=0:120,loudnorm=I=-16:TP=-1.5:LRA=11" \
  -ar 48000 -c:a pcm_s16le assets/audio/voice.wav

# Music -4.5 dB, pushed down a further ~6 dB while the voice speaks (sidechain).
ffmpeg -y -loglevel error -i assets/audio/music.wav -i assets/audio/voice.wav -filter_complex \
  "[0:a]volume=-4.5dB[m];[1:a]aformat=channel_layouts=stereo[sc];[m][sc]sidechaincompress=threshold=0.02:ratio=6:attack=60:release=500:makeup=1[out]" \
  -map "[out]" -ar 48000 -c:a pcm_s16le assets/audio/music-ducked.wav
echo "mixed $V"
