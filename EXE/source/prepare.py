"""Download and check the desktop dependencies in the installer's staging folder."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zipfile

import requests

ROOT = Path(__file__).resolve().parent
PREVIOUS = ROOT.parent / "App"
BACKGROUND_MODEL = "BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx"
BACKGROUND_BYTES = 224_005_088
FILES = {
    "yt-dlp": (
        "https://github.com/yt-dlp/yt-dlp/releases/download/2026.12.06/yt-dlp.exe",
        "ac8abef21e2c2a6a341cff7969b05497aad40390b22beb5ab1bd1cdcf8792df5",
        {"yt-dlp.exe": None},
    ),
    "Node.js": (
        "https://nodejs.org/dist/v24.24.0/node-v24.24.0-win-x64.zip",
        "97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc",
        {"node-v24.24.0-win-x64/node.exe": "48d1892809ac34d21aed7b21b3fbf6d6a4273b34a6637215e02f2d8fcefcb38e"},
    ),
    "FFmpeg": (
        "https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.1-essentials_build.zip",
        "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",
        {"ffmpeg-9.1-essentials_build/bin/ffmpeg.exe": "ed8f66cb877087a96f5bbb40a2944f0e764f2ad8870d5cb647360d912e62bc07",
         "ffmpeg-9.1-essentials_build/bin/ffprobe.exe": "df0199f606faa88e9ad192732a7c3987acfb647663534c297772e17730611a08"},
    ),
    "Background": (
        "https://github.com/danielgatis/rembg/releases/download/v0.0.0/" + BACKGROUND_MODEL,
        "5600024376f572a557870a5eb0afb1e5961636bef4e1e22132025467d0f03333",
        {BACKGROUND_MODEL: None},
    ),
    "Audio": (
        "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/UVR-MDX-NET-Inst_HQ_3.onnx",
        "317554b07fe1ea5279a77f2b1520a41ea4b93432560c4ffd08792c30fddf9adc",
        {"UVR-MDX-NET-Inst_HQ_3.onnx": None},
    ),
}


def valid(path, digest):
    if not path.is_file() or path.is_symlink():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def download(url, dest, digest, limit):
    for attempt in range(3):
        try:
            with requests.get(url, stream=True, timeout=(12, 45)) as response:
                response.raise_for_status()
                size = 0
                with dest.open("wb") as out:
                    for chunk in response.iter_content(512 * 1024):
                        size += len(chunk)
                        if size > limit:
                            raise ValueError("Unexpectedly large download.")
                        out.write(chunk)
            if not valid(dest, digest):
                raise ValueError("The downloaded file did not match the expected SHA-256.")
            return
        except (requests.RequestException, OSError) as exc:
            if attempt == 2:
                raise RuntimeError("Download failed. Check your connection and retry setup.") from exc
            time.sleep(2 ** attempt)


def install(label):
    url, digest, members = FILES[label]
    target = {Path(member).name: expected or digest for member, expected in members.items()}
    for directory in (ROOT, PREVIOUS):
        if all(valid(directory / name, sha) for name, sha in target.items()):
            if directory != ROOT:
                for name in target:
                    shutil.copyfile(directory / name, ROOT / name)
            print("Verified " + label, flush=True)
            return
    temp = ROOT / "download.part"
    try:
        print("Downloading " + label, flush=True)
        download(url, temp, digest, BACKGROUND_BYTES if label == "Background" else 200 * 1024 * 1024)
        if url.endswith(".zip"):
            with zipfile.ZipFile(temp) as archive:
                for name in members:
                    with archive.open(name) as src, (ROOT / Path(name).name).open("wb") as dst:
                        shutil.copyfileobj(src, dst)
        else:
            temp.replace(ROOT / next(iter(target)))
        for name, sha in target.items():
            if not valid(ROOT / name, sha):
                raise ValueError("Unexpected file contents for " + name)
        print("Verified " + label, flush=True)
    finally:
        temp.unlink(missing_ok=True)


def check():
    import flask, flask_cors, flask_limiter, numpy, onnxruntime, waitress
    from PIL import Image
    from local_background import background_model
    background_model()
    for exe in ["yt-dlp", "node", "ffmpeg", "ffprobe"]:
        flag = "-version" if exe.startswith("ff") else "--version"
        args = [ROOT / (exe + ".exe"), flag]
        if exe == "yt-dlp":
            args.insert(1, "--ignore-config")
        subprocess.run(args, check=True, timeout=45, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    if not (ROOT / "spark-template/dist/index.html").is_file():
        raise RuntimeError("Missing application interface.")
    print("The local tools are ready.", flush=True)


if __name__ == "__main__":
    try:
        if sys.argv[1] == "check":
            check()
        else:
            install(sys.argv[1])
    except Exception as exc:
        print(f"{sys.argv[1]}: {exc}", flush=True)
        sys.exit(1)
