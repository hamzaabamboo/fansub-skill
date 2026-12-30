"""Find where a short clip recurs in the same recording, by normalised waveform correlation.

For recaps and cold opens that replay earlier audio: the clip (a:b seconds) is correlated against the rest of the signal
(from `skip` seconds on) with the first difference of the waveform (removes slow level and DC drift), FFT-based, divided by the
local energy of the candidate window. Prints the best match, its correlation r and the best match a second away from it
(`next`). A replay of the identical audio reaches r close to 1 with a clear gap to `next`; a re-recorded or re-voiced line does
not. A match shows that the SAME recording recurs, so speaker evidence from one copy transfers to the other; it says nothing
about who spoke.
usage: uv run --no-project --with numpy python3 audio_repeat.py <16k_mono_16bit.wav> <skip_seconds> <start:end> [<start:end> ...]
"""
import sys
import wave

import numpy as np


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    with wave.open(sys.argv[1]) as source:
        rate = source.getframerate()
        if (source.getnchannels(), source.getsampwidth()) != (1, 2):
            sys.exit("wav must be mono 16-bit")
        audio = np.frombuffer(source.readframes(source.getnframes()), "<i2").astype(np.float64) / 32768
    skip = float(sys.argv[2])
    signal = np.diff(audio)[int(skip * rate):]
    size = 1 << int(np.ceil(np.log2(len(signal) + int(skip * rate))))
    spectrum = np.fft.rfft(signal, size)
    energy = np.concatenate(([0.0], np.cumsum(signal ** 2)))
    for span in sys.argv[3:]:
        a, b = map(float, span.split(":"))
        clip = np.diff(audio[int(a * rate):int(b * rate) + 1])
        n = len(clip)
        corr = np.fft.irfft(spectrum * np.conj(np.fft.rfft(clip, size)), size)[:len(signal) - n]
        norm = np.sqrt(np.maximum(energy[n:n + len(corr)] - energy[:len(corr)], 1e-9) * np.sum(clip ** 2))
        score = corr / norm
        best = int(np.argmax(score))
        rest = score.copy()
        rest[max(0, best - rate):best + rate] = -1
        print(f"{a:.2f}-{b:.2f} -> {skip + best / rate:.2f}-{skip + (best + n) / rate:.2f} r={score[best]:.3f} next={rest.max():.3f}")


if __name__ == "__main__":
    main()
