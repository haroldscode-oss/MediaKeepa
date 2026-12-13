"""Stereo vocal / accompaniment separation with local CPU inference and bounded memory."""
from contextlib import ExitStack
from functools import lru_cache
import os
from pathlib import Path
import subprocess
import wave

RATE = 44100
# UVR-MDX-NET-Inst_HQ_3 uses 3072 frequency bins and 256 centered STFT frames.
NFFT, HOP, FRAMES = 6144, 1024, 256
SIZE = HOP * (FRAMES - 1)
EDGE = NFFT // 2
VALID = SIZE - 2 * EDGE
OVERLAP = 16 * HOP
STEP = VALID - OVERLAP


@lru_cache(maxsize=1)
def model():
    import onnxruntime as ort
    from prepare import FILES, valid
    path = Path(__file__).with_name("UVR-MDX-NET-Inst_HQ_3.onnx")
    if not valid(path, FILES["Audio"][1]):
        raise RuntimeError("Reinstall MediaKeepa to restore the audio model.")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = min(4, os.cpu_count() or 2)
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])


def instrumental(chunk, session):
    import numpy as np
    window = np.hanning(NFFT + 1)[:-1].astype("float32")
    padded = np.pad(chunk.T, ((0, 0), (EDGE, EDGE)), mode="reflect")
    frames = np.lib.stride_tricks.sliding_window_view(padded, NFFT, axis=1)[:, ::HOP]
    spectrum = np.fft.rfft(frames * window, axis=-1)[:, :, :-1]
    values = np.stack((spectrum.real, spectrum.imag), axis=1).reshape(4, FRAMES, EDGE)
    feed = np.ascontiguousarray(values.transpose(0, 2, 1)[None], dtype="float32")
    feed[:, :, :3] = 0
    prediction = session.run(None, {session.get_inputs()[0].name: feed})[0][0]
    complex_frames = (prediction[::2] + 1j * prediction[1::2]).transpose(0, 2, 1)
    samples = np.fft.irfft(complex_frames, n=NFFT, axis=-1) * window
    output = np.zeros_like(padded)
    weight = np.zeros(padded.shape[1], dtype="float32")
    squared = window * window
    for n in range(FRAMES):
        region = slice(n * HOP, n * HOP + NFFT)
        output[:, region] += samples[:, n]
        weight[region] += squared
    useful = slice(2 * EDGE, -2 * EDGE)
    return (output[:, useful] * 1.022 / weight[useful]).T


def write_pcm24(stream, samples):
    import numpy as np
    pcm = np.rint(np.clip(samples, -1, 1) * 8388607).astype("<i4")
    stream.writeframesraw(pcm.view(np.uint8).reshape(-1, 4)[:, :3].tobytes())


def separate(job, input_path, server):
    import numpy as np
    session = model()
    stems = {key: f"{job}_{key}.wav" for key in ("vocals", "music")}
    fade = np.linspace(0, 1, OVERLAP, dtype="float32")[:, None]
    with ExitStack() as stack:
        outputs = {}
        for key, name in stems.items():
            out = stack.enter_context(wave.open(os.path.join(server.temp_downloads_path, name), "wb"))
            out.setparams((2, 3, RATE, 0, "NONE", "not compressed"))
            outputs[key] = out
        args = [server.find_ffmpeg(), "-hide_banner", "-v", "error", "-nostdin",
                "-protocol_whitelist", "file,pipe", "-i", str(input_path), "-map", "0:a:0",
                "-ar", str(RATE), "-ac", "2", "-f", "f32le", "pipe:1"]
        with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as decoder:
            chunk = np.zeros((EDGE, 2), dtype="float32")
            tail = None
            total = 0
            try:
                while True:
                    block = decoder.stdout.read((SIZE - len(chunk)) * 8)
                    chunk = np.concatenate((chunk, np.frombuffer(block, "<f4").reshape(-1, 2)))
                    count = len(chunk) - EDGE
                    if count <= 0:
                        break
                    remainder = chunk[STEP:].copy()
                    if len(chunk) < SIZE:
                        chunk = np.pad(chunk, ((0, SIZE - len(chunk)), (0, 0)))
                    music = instrumental(chunk, session)
                    if tail is not None:
                        music[:OVERLAP] = tail * (1 - fade) + music[:OVERLAP] * fade
                    count = min(count, STEP)
                    write_pcm24(outputs["music"], music[:count])
                    write_pcm24(outputs["vocals"], chunk[EDGE:EDGE + count] - music[:count])
                    total += count
                    if count < STEP:
                        break
                    tail = music[STEP:].copy()
                    chunk = remainder
                    server.update_audio_separator_job(job, message=f"Separated {total // RATE} seconds on this PC.")
                if decoder.wait() or not total:
                    raise ValueError("Could not decode the audio file.")
            finally:
                if decoder.poll() is None:
                    decoder.kill()
    return stems
