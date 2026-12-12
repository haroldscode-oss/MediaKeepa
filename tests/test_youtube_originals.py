import atexit
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

_downloads = tempfile.TemporaryDirectory(prefix="mediakeepa-backup-tests-")
atexit.register(_downloads.cleanup)
os.environ.setdefault("MEDIAKEEPA_TEMP_DOWNLOADS_DIR", _downloads.name)

import server
import youtube_originals


DEMO_ID = "MkDemoVid01"
URL = f"https://www.youtube.com/watch?v={DEMO_ID}"
FFMPEG = server.find_ffmpeg()
PROBE = shutil.which("ffprobe") or shutil.which(str(server.ROOT_DIR / "ffprobe"))


@unittest.skipUnless(FFMPEG and PROBE, "requires FFmpeg and ffprobe")
class OriginalFallbackTests(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.jobs = temp / "jobs"
        self.jobs.mkdir()
        self.media = temp / f"{DEMO_ID}.mp4"
        self.enterContext(patch.dict(os.environ, MEDIAKEEPA_YOUTUBE_ORIGINALS_DIR=str(temp)))
        self.enterContext(patch.object(server, "temp_downloads_path", str(self.jobs)))
        self.enterContext(patch.object(server, "youtube_access", server.YouTubeAccessMonitor()))
        self.enterContext(patch.dict(server.video_cache, clear=True))
        self.enterContext(patch.dict(server.download_progress, clear=True))
        self.client = server.app.test_client()
        self.cover = self.enterContext(patch.object(server, "public_youtube_cover", return_value=None))
        self.extract = self.enterContext(patch.object(server, "run_yt_dlp_with_clients"))
        self.extract.side_effect = server.YouTubeAuthenticationRequired(server.YOUTUBE_SIGN_IN_MESSAGE)

    def make_clip(self, audio=True):
        args = [FFMPEG, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=12"]
        if audio:
            args += ["-f", "lavfi", "-i", "sine=frequency=660:sample_rate=44100", "-c:a", "aac"]
        subprocess.run([*args, "-t", "1.6", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-metadata", "title=MediaKeepa demo", str(self.media)], check=True)

    def request_download(self, fmt):
        response = self.client.post("/download", json={
            "url": URL, "format": fmt, "quality": "144p" if fmt == "mp4" else None,
            "bitrate": "128kbps",
        })
        sid = response.get_json()["session_id"]
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            data = self.client.get("/download-progress/" + sid).get_json()
            if data["status"] in ("complete", "error"):
                return data
            time.sleep(0.04)
        self.fail(f"Download did not finish: {data}")

    def assert_file(self, fmt, expected):
        data = self.request_download(fmt)
        self.assertEqual(data["status"], "complete", data)
        self.assertEqual(data["source"], "original")
        self.assertTrue(data["filename"].endswith("." + fmt))
        target = self.jobs / ("received." + fmt)
        with self.client.get("/get-file/" + data["filename"]) as response:
            self.assertEqual(response.status_code, 200)
            target.write_bytes(response.data)
        probe = subprocess.check_output([
            PROBE, "-v", "error", "-show_entries", "stream=codec_type,height,bit_rate", "-of", "json", str(target),
        ])
        streams = json.loads(probe)["streams"]
        self.assertEqual([s["codec_type"] for s in streams], expected)
        if fmt == "mp4":
            self.assertEqual(streams[0]["height"], 144)
        if fmt == "mp3":
            self.assertEqual(int(streams[0]["bit_rate"]), 128000)
        self.assertTrue(self.media.exists())

    def test_sign_in_switches_to_matching_original_and_new_lookup_retries_youtube(self):
        self.make_clip()
        response = self.client.post("/video-info", json={"url": URL + "&list=RD" + DEMO_ID})
        info = response.get_json()
        self.assertEqual(info["source"], "original")
        self.cover.assert_not_called()
        self.assertEqual(info["title"], "MediaKeepa demo")
        self.assertNotIn(str(self.media), response.get_data(as_text=True))
        self.assertEqual(info["availableQualities"], ["144p"])
        self.assertEqual(info["availableFormats"], dict(video=True, audio=True, image=False, captions=False))
        self.assertEqual(self.client.post("/download", json={"url": URL, "format": "png"}).status_code, 409)
        with patch.object(server, "build_yt_dlp_command", side_effect=AssertionError("Unexpected second extraction")):
            self.assert_file("mp4", ["video", "audio"])
            self.assert_file("mp3", ["audio"])
        self.assertIn(DEMO_ID, server.youtube_access.recent)
        self.extract.side_effect = None
        self.extract.return_value = Mock(returncode=0, stdout=json.dumps({
            "title": "Back online", "extractor": "youtube", "formats": [{"vcodec": "h264", "acodec": "aac"}],
        })), "default"
        ready = self.client.post("/video-info", json={"url": URL}).get_json()
        self.assertEqual(ready["title"], "Back online")
        self.assertNotEqual(ready.get("source"), "original")

    def test_rate_limit_during_download_also_switches(self):
        self.make_clip()
        command = [sys.executable, "-c", "print('ERROR: [youtube] HTTP Error 429: Too Many Requests'); exit(1)"]
        with patch.object(server, "build_yt_dlp_command", return_value=command) as build:
            self.assert_file("mp4", ["video", "audio"])
        build.assert_called_once()

    def test_missing_incomplete_or_unrelated_copy_cannot_unlock_downloads(self):
        self.make_clip(audio=False)
        for url in [URL, "https://youtu.be/MkDemoVid02"]:
            response = self.client.post("/video-info", json={"url": url})
            self.assertEqual(response.status_code, 503)
            self.assertFalse(any(response.get_json()["availableFormats"].values()))
        self.media.write_bytes(b"not video")
        self.assertIsNone(youtube_originals.lookup(DEMO_ID, FFMPEG))
        self.assertIsNone(youtube_originals.lookup("../secret", FFMPEG))

    def test_catalog_cannot_be_populated_by_visitor_downloads(self):
        self.make_clip()
        with patch.object(server, "temp_downloads_path", str(self.media.parent)):
            self.assertIsNone(server.youtube_backup(URL, server.YOUTUBE_SIGN_IN_MESSAGE))

    def test_transfer_failure_disables_previous_image_offer(self):
        self.extract.side_effect = None
        self.extract.return_value = Mock(returncode=0, stdout=json.dumps({
            "id": DEMO_ID, "extractor": "youtube", "formats": [{"vcodec": "h264", "acodec": "aac"}],
        })), "default"
        info = self.client.post("/video-info", json={"url": URL}).get_json()
        self.assertTrue(info["availableFormats"]["image"])
        command = [sys.executable, "-c", "print('ERROR: format unavailable'); exit(1)"]
        with patch.object(server, "build_yt_dlp_command", return_value=command):
            self.assertTrue(self.request_download("mp4")["imageUnavailable"])
        self.assertEqual(self.client.post("/download", json={"url": URL, "format": "png"}).status_code, 409)

    def test_removed_copy_or_session_error_leaves_no_download_offer(self):
        self.make_clip()
        self.extract.side_effect = server.YouTubeAuthenticationRequired(server.YOUTUBE_COOKIE_ERROR_MESSAGE)
        self.assertEqual(self.client.post("/video-info", json={"url": URL}).status_code, 503)
        self.extract.side_effect = server.YouTubeAuthenticationRequired(server.YOUTUBE_LIMIT_MESSAGE)
        self.assertEqual(self.client.post("/video-info", json={"url": URL}).status_code, 200)
        self.media.unlink()
        result = self.request_download("mp4")
        self.assertEqual(result["status"], "error")
        self.assertFalse(any(result["availableFormats"].values()))
        self.assertFalse(list(self.jobs.iterdir()))
