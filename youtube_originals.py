"""An optional catalog of operator-supplied MP4s approved for public download.

The catalog is read-only. Files are never populated from visitor downloads.
"""

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading


_conversions = threading.BoundedSemaphore(2)
_formats = {"mp4", "webm", "mkv", "mp3", "flac", "m4a"}


@dataclass(frozen=True)
class Original:
    path: Path
    title: str
    height: int
    duration: int

    def info(self):
        sizes = [4320, 2160, 1440, 1080, 720, 480, 360, 240, 144]
        labels = {4320: "8K", 2160: "4K", 1440: "2K"}
        return {
            "status": "success", "source": "original", "extractor": "youtube",
            "title": self.title, "uploader": "Authorized backup copy",
            "mediaType": "video", "duration": f"{self.duration // 60}:{self.duration % 60:02d}",
            "availableFormats": {"video": True, "audio": True, "image": False, "captions": False},
            "availableQualities": [labels.get(h, f"{h}p") for h in sizes if h <= self.height],
        }


def lookup(video_id, ffmpeg, downloads_dir=None):
    root = os.environ.get("MEDIAKEEPA_YOUTUBE_ORIGINALS_DIR")
    if not root or not ffmpeg or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id or ""):
        return None
    try:
        directory = Path(root).resolve(strict=True)
        if downloads_dir and directory.is_relative_to(Path(downloads_dir).resolve()):
            return None
        candidate = directory / f"{video_id}.mp4"
        if candidate.is_symlink() or not candidate.is_file():
            return None
        path = candidate.resolve(strict=True)
        if path.parent != directory or path.name != candidate.name:
            return None
        probe = Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix)
        binary = str(probe) if probe.is_file() else shutil.which("ffprobe")
        if not binary:
            return None
        result = subprocess.run([
            binary, "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
            "-show_entries", "stream=codec_type,height:stream_disposition=attached_pic:format=duration:format_tags=title",
            "-of", "json", str(path),
        ], capture_output=True, check=True, timeout=8)
        data = json.loads(result.stdout)
        streams = data["streams"]
        video = next((s for s in streams if s["codec_type"] == "video"
                      and not s.get("disposition", {}).get("attached_pic")), None)
        if not video or not any(s["codec_type"] == "audio" for s in streams):
            return None
        duration = float(data["format"]["duration"])
        height = int(video["height"])
        if not math.isfinite(duration) or duration <= 0 or height < 144:
            return None
        title = data["format"].get("tags", {}).get("title") or f"Video {video_id}"
        return Original(path, title[:120], height, max(1, round(duration)))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return None


def render(original, ffmpeg, output_dir, session_id, fmt, height=None, bitrate=None):
    """Only write a new job file. Never move or serve the catalog file itself."""
    if fmt not in _formats or not _conversions.acquire(blocking=False):
        return None
    target = Path(output_dir) / f"{session_id}_backup.{fmt}"
    try:
        args = [ffmpeg, "-nostdin", "-v", "error", "-n", "-protocol_whitelist", "file",
                "-f", "mov", "-i", str(original.path), "-map_metadata", "-1", "-map_chapters", "-1"]
        if fmt in {"mp3", "m4a", "flac"}:
            encoder = {"mp3": "libmp3lame", "m4a": "aac", "flac": "flac"}[fmt]
            args += ["-vn", "-map", "0:a:0", "-c:a", encoder]
            if fmt != "flac":
                rate = str(bitrate or "").removesuffix("kbps")
                args += ["-b:a", (rate if rate in {"320", "256", "192", "160", "128", "96", "64"} else "192") + "k"]
        else:
            args += ["-map", "0:V:0", "-map", "0:a:0"]
            scale = height and 144 <= height < original.height
            if scale:
                args += ["-vf", f"scale=-2:{height}"]
            if fmt == "webm":
                args += ["-c:v", "libvpx-vp9", "-speed", "5", "-c:a", "libopus"]
            elif scale:
                args += ["-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac"]
            else:
                args += ["-c", "copy"]
        subprocess.run([*args, "-threads", "2", str(target)], timeout=180, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not target.stat().st_size:
            target.unlink(missing_ok=True)
            return None
        return str(target)
    except (OSError, subprocess.SubprocessError):
        target.unlink(missing_ok=True)
        return None
    finally:
        _conversions.release()
