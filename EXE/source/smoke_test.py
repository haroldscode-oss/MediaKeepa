"""Exercise an installed copy, isolated from the regular desktop profile."""
import argparse
import io
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time
from urllib.parse import quote
import wave
import zipfile

import numpy as np
from PIL import Image
import requests


def wait_job(session, path, timeout=120):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        response = session.get(path, timeout=10)
        response.raise_for_status()
        data = response.json()
        if data["status"] in {"complete", "completed"}:
            return data
        if data["status"] == "error":
            raise RuntimeError(data["message"])
        time.sleep(0.3)
    raise TimeoutError(path)


def test_interface(session, base):
    for path in ("/ping", "/downloader", "/audio-separator", "/background-remover"):
        page = session.get(base + path, timeout=10)
        page.raise_for_status()
        assert page.headers.get("Access-Control-Allow-Origin") == base
    assert "fonts.googleapis.com" not in page.text
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+\.(?:css|js))"', page.text)
    bundles = {}
    for asset in assets:
        response = session.get(base + asset, timeout=10)
        response.raise_for_status()
        bundles.setdefault(Path(asset).suffix, []).append(response.text)
    assert "Compare background" in "".join(bundles[".js"])
    styles = "".join(bundles[".css"])
    assert ".mk-cutout" in styles and "plus-lighter" in styles and "prefers-reduced-motion" in styles
    assert "fonts.gstatic.com" not in styles
    fonts = set(re.findall(r'url\((/assets/inter-[^()]+\.woff2)\)', styles))
    expected = {p.read_bytes() for p in Path(__file__).with_name("inter").glob("*.woff2")}
    assert len(fonts) == len(expected) == 7
    assert {session.get(base + url, timeout=10).content for url in fonts} == expected
    print("All seven original Inter files served locally.")
    assert session.get(base + "/compute/api/status", timeout=10).status_code == 403
    print("Private API, three app pages and desktop comparison assets verified.")


def test_processing(session, base, root):
    logo = (Path(__file__).resolve().parents[2] / "branding/MediaKeepa.png").read_bytes()
    job = session.post(base + "/api/background-remover", files={"image": ("test.png", logo)}, timeout=15)
    assert job.status_code == 202, job.text
    image = wait_job(session, base + "/api/background-remover/status/" + job.json()["job_id"])
    assert image["processor"] == "local-birefnet-lite"
    preview = session.get(base + image["preview_url"], timeout=15)
    preview.raise_for_status()
    png = session.get(base + image["download_url"], timeout=15)
    png.raise_for_status()
    assert preview.content == png.content and png.headers["Content-Disposition"].startswith("attachment")
    with Image.open(io.BytesIO(png.content)) as im:
        assert im.mode == "RGBA" and im.size == (800, 800)
        assert im.getchannel("A").getextrema() == (0, 255)
        print("Background removal", im.size, im.mode, im.getchannel("A").getextrema())

    # The second block is short, exercising the crossfade and final sample count.
    source = io.BytesIO()
    t = np.arange(7 * 44100) / 44100
    signal = np.stack([0.28 * np.sin(440 * np.pi * 2 * t) + 0.12 * np.sin(120 * np.pi * 2 * t),
                       0.28 * np.sin(440 * np.pi * 2 * t) + 0.12 * np.sin(160 * np.pi * 2 * t)], axis=1)
    with wave.open(source, "wb") as out:
        out.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
        out.writeframes((32767 * signal).astype("<i2").tobytes())
    job = session.post(base + "/api/audio-separator", files={"audio": ("sample.wav", source.getvalue())}, timeout=15)
    assert job.status_code == 202, job.text
    result = wait_job(session, base + "/api/audio-separator/status/" + job.json()["job_id"])
    tracks = []
    for stem in result["stems"]:
        data = session.get(base + stem["download_url"], timeout=15).content
        with wave.open(io.BytesIO(data)) as wav:
            assert (wav.getnframes(), wav.getsampwidth(), wav.getnchannels()) == (len(t), 3, 2)
            raw = np.frombuffer(wav.readframes(len(t)), np.uint8).reshape(-1, 3).astype(np.int32)
            samples = ((raw[:,0] << 8) | (raw[:,1] << 16) | (raw[:,2] << 24)) / (2 ** 31)
            tracks.append(samples.reshape(-1, 2))
            print(stem["name"], wav.getnframes(), "samples, RMS", np.sqrt(np.mean(samples**2)))
    assert len(tracks) == 2 and all(np.any(x) for x in tracks)
    assert np.max(np.abs(sum(tracks) - signal)) < 0.0001
    archive = session.get(base + result["archive_url"], timeout=15)
    with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
        assert set(z.namelist()) == {"MediaKeepa_Vocals.wav", "MediaKeepa_Music.wav"} and z.testzip() is None
    print("Audio and ZIP verified.")


def test_media(session, base, root, url):
    meta = session.post(base + "/video-info", json={"url": url}, timeout=65).json()
    print("Downloader", meta.get("title"), meta.get("availableFormats"), meta.get("message"))
    for fmt in ("png", "mp4", "mp3"):
        start = session.post(base + "/download", json={"url": url, "format": fmt, "quality": "1080p" if fmt == "mp4" else None}, timeout=10)
        start.raise_for_status()
        job = wait_job(session, base + "/download-progress/" + start.json()["session_id"])
        contents = session.get(base + "/get-file/" + quote(job["filename"], safe=""), timeout=30).content
        assert len(contents) == job["file_size_bytes"]
        if fmt == "png":
            with Image.open(io.BytesIO(contents)) as im:
                print(im.format, im.size)
                assert im.format == "PNG"
                im.verify()
        else:
            with tempfile.TemporaryDirectory() as tmp:
                file = Path(tmp) / ("media." + fmt)
                file.write_bytes(contents)
                probe = subprocess.check_output([root / "ffprobe.exe", "-v", "error", "-show_entries",
                    "stream=codec_type,codec_name,width,height:format=duration", "-of", "json", file])
                info = json.loads(probe)
                print(fmt, info)
                streams = {s["codec_type"] for s in info["streams"]}
                assert "audio" in streams and (fmt != "mp4" or "video" in streams)
                assert float(info["format"]["duration"]) > 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", help="Optional URL for a full online download test")
    parser.add_argument("--busy-port", action="store_true", help="Simulate the preferred port being in use at launch")
    parser.add_argument("--app", type=Path, default=Path(os.environ["LOCALAPPDATA"]) / "Programs/MediaKeepa/App")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp, socket.socket() as blocker:
        root = args.app.resolve()
        if args.busy_port:
            try:
                blocker.bind(("127.0.0.1", 48573))
                blocker.listen(1)
            except OSError as exc:
                if exc.winerror not in (10048, 10013):
                    raise
        windows = Path(os.environ["SystemRoot"])
        env = {**os.environ, "LOCALAPPDATA": temp, "PORT": "unused",
               "PATH": os.pathsep.join(map(str, [windows / "System32", windows]))}
        if not args.url:
            env.update(HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                       NO_PROXY="127.0.0.1,localhost")
        child = subprocess.Popen([root / "python/python.exe", "-B", "-u", "desktop.py"], cwd=root,
                                 env=env, stdout=subprocess.PIPE,
                                 creationflags=subprocess.CREATE_NO_WINDOW, text=True)
        try:
            port, key = child.stdout.readline().strip().split()
            if args.busy_port:
                assert port != "48573"
                print("Alternate local port verified.")
            base = "http://127.0.0.1:" + port
            session = requests.Session()
            session.trust_env = False
            assert session.get(base + "/ping", timeout=10).status_code == 403
            session.headers.update({"X-MediaKeepa-Session": key, "Origin": base})
            test_interface(session, base)
            test_processing(session, base, root)
            if args.url:
                test_media(session, base, root, args.url)
        finally:
            child.terminate()
            child.wait(timeout=15)
