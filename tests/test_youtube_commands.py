import atexit
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

_test_downloads = tempfile.TemporaryDirectory(prefix="mediakeepa-youtube-test-")
atexit.register(_test_downloads.cleanup)
os.environ.setdefault("MEDIAKEEPA_TEMP_DOWNLOADS_DIR", _test_downloads.name)

import server
from server import app, build_yt_dlp_command, run_yt_dlp_with_clients, summarize_yt_dlp_failure


WATCH_URL = "https://www.youtube.com/watch?v=FQiMmwxM71w"
RADIO_URL = WATCH_URL + "&list=RDFQiMmwxM71w&start_radio=1"
SIGN_IN_ERROR = "ERROR: [youtube] FQiMmwxM71w: Sign in to confirm you’re not a bot."
PUBLIC_COVER = "https://i.ytimg.com/vi/FQiMmwxM71w/hqdefault.jpg"


def oembed_result(thumbnail=PUBLIC_COVER):
    response = Mock(status_code=200)
    response.json.return_value = {
        "type": "video", "title": "Example song", "author_name": "Example artist", "thumbnail_url": thumbnail,
    }
    return response


def media_result():
    return Mock(returncode=0, stdout=json.dumps({
        "id": "FQiMmwxM71w", "title": "Example song", "extractor": "youtube",
        "formats": [{"vcodec": "h264", "acodec": "none"}, {"acodec": "aac", "vcodec": "none"}],
    }))


class YouTubeCommandTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(server, "youtube_access", server.YouTubeAccessMonitor()))
        self.enterContext(patch.dict(server.video_cache, clear=True))
        self.enterContext(patch.dict(server.download_progress, clear=True))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(server, "ROOT_DIR", Path(folder)))
        self.enterContext(patch.object(server, "temp_downloads_path", folder))
        self.enterContext(patch.object(server, "YOUTUBE_COOKIES_FROM_BROWSER", ""))
        self.enterContext(patch.object(server, "YOUTUBE_GUEST_CLIENTS", ""))
        self.enterContext(patch.dict(os.environ, YT_COOKIES_FILE=""))

    def test_radio_link_uses_single_video_and_no_browser_session_by_default(self):
        command = build_yt_dlp_command(["yt-dlp", "--dump-json"], RADIO_URL)
        self.assertEqual(command[-1], WATCH_URL)
        self.assertNotIn("--cookies", command)
        self.assertNotIn("--cookies-from-browser", command)

    @patch("server.requests.get")
    @patch("server.subprocess.run")
    def test_different_public_videos_detect_a_wider_block_without_breaking_ping(self, run, get):
        run.return_value = Mock(returncode=1, stdout="", stderr=SIGN_IN_ERROR)
        client = app.test_client()
        for url, multiple in [(RADIO_URL, False), (WATCH_URL, False),
                              ("https://youtu.be/gu1Ir1-SQKQ", True)]:
            data = client.post("/video-info", json={"url": url}).get_json()
            self.assertEqual(data["downloadUnavailable"]["multipleVideosAffected"], multiple)
            self.assertFalse(any(data["availableFormats"].values()))
        self.assertEqual(run.call_count, 3)
        self.assertEqual(client.get("/ping").get_json()["status"], "ok")

    def test_challenge_window_expires_and_resets_after_a_completed_download(self):
        detector = server.youtube_access
        with patch("server.time.monotonic", side_effect=[0, 301, 302, 303, 304]):
            self.assertFalse(detector.challenged("one"))
            self.assertFalse(detector.challenged("two"))
            self.assertTrue(detector.challenged("three"))
            self.assertTrue(detector.challenged("four"))
            self.assertEqual(len(detector.recent), 2)
            detector.media_delivered()
            self.assertFalse(detector.challenged("three"))

    def test_cookie_errors_do_not_count_as_an_upstream_challenge(self):
        result = server.youtube_unavailable(WATCH_URL, server.YOUTUBE_COOKIE_ERROR_MESSAGE)
        self.assertNotIn("multipleVideosAffected", result)
        self.assertFalse(server.youtube_access.recent)

    @patch("server.YOUTUBE_GUEST_ONLY", True)
    @patch("server.YOUTUBE_COOKIES_FROM_BROWSER", "firefox:someone")
    def test_local_downloader_never_uses_configured_session(self):
        (server.ROOT_DIR / "youtube_cookies.txt").touch()
        for args in (["--dump-json"], ["-f", "best"]):
            command = build_yt_dlp_command(["yt-dlp", *args], RADIO_URL)
            self.assertIn("--ignore-config", command)
            self.assertNotIn("--cookies", command)
            self.assertNotIn("--cookies-from-browser", command)

    @patch("server.YOUTUBE_GUEST_CLIENTS", "default,tv,android_vr,web_embedded,web_safari")
    def test_combined_players_only_apply_to_signed_out_youtube_extraction(self):
        for args in (["--dump-json"], ["-f", "best"]):
            command = build_yt_dlp_command(["yt-dlp", *args], RADIO_URL)
            self.assertIn("youtube:player_client=default,tv,android_vr,web_embedded,web_safari", command)
            self.assertEqual(command[-1], WATCH_URL)
        explicit = build_yt_dlp_command(["yt-dlp"], RADIO_URL, "tv")
        self.assertEqual(explicit.count("--extractor-args"), 1)
        self.assertIn("youtube:player_client=tv", explicit)
        self.assertNotIn("--extractor-args", build_yt_dlp_command(["yt-dlp"], "https://example.org/"))
        with patch.object(server, "YOUTUBE_COOKIES_FROM_BROWSER", "firefox"):
            self.assertNotIn("--extractor-args", build_yt_dlp_command(["yt-dlp"], RADIO_URL))

    @patch("server.YOUTUBE_COOKIES_FROM_BROWSER", "firefox:example")
    def test_browser_session_only_for_recognized_youtube_videos(self):
        for args in (["--dump-json"], ["-f", "best"], ["--list-subs"]):
            command = build_yt_dlp_command(["yt-dlp", *args], RADIO_URL)
            self.assertEqual(command[-3:], ["--cookies-from-browser", "firefox:example", WATCH_URL])
        for url in ("https://youtube.com.example.org/watch?v=FQiMmwxM71w",
                    "https://youtube.com/redirect?q=https://example.org",
                    "https://youtu.be/not-valid", "https://example.org/?url=" + WATCH_URL):
            self.assertNotIn("--cookies-from-browser", build_yt_dlp_command(["yt-dlp"], url))

    @patch("server.YOUTUBE_COOKIES_FROM_BROWSER", "firefox")
    def test_cookie_file_takes_priority_without_exporting_browser_cookies(self):
        cookie_path = server.ROOT_DIR / "youtube_cookies.txt"
        cookie_path.touch()
        command = build_yt_dlp_command(["yt-dlp"], RADIO_URL)
        self.assertEqual(command[-3:], ["--cookies", str(cookie_path), WATCH_URL])
        self.assertNotIn("--cookies-from-browser", command)
        self.assertNotIn("--cookies", build_yt_dlp_command(["yt-dlp"], "https://example.org"))

    def test_mp4_selector_requires_audio_even_without_ffmpeg(self):
        with patch("server.find_ffmpeg", return_value=None):
            options = server.youtube_mp4_options(720)
            self.assertEqual(options, ["-f", "best[height<=720][ext=mp4]/best[ext=mp4]"])
        with patch("server.find_ffmpeg", return_value="ffmpeg"):
            options = server.youtube_mp4_options(1080)
            self.assertIn("bestvideo*[height<=1080][ext=mp4]+bestaudio[ext=m4a]", options[1])
            self.assertIn("--merge-output-format", options)

    @patch("server.threading")
    @patch("server.find_ffmpeg", return_value="ffmpeg")
    def test_mkv_remuxes_single_streams_as_well_as_merging_tracks(self, _ffmpeg, threading):
        for quality in ("720p", None):
            with self.subTest(quality=quality):
                response = app.test_client().post("/download", json={
                    "url": RADIO_URL, "format": "mkv", "quality": quality,
                })
                self.assertEqual(response.get_json()["status"], "started")
                command = threading.Thread.call_args.kwargs["args"][5]
                for flag in ("--merge-output-format", "--remux-video"):
                    self.assertEqual(command[command.index(flag) + 1], "mkv")
                selector = command[command.index("-f") + 1]
                self.assertEqual("[height<=720]" in selector, bool(quality))

    @patch("server.subprocess.Popen")
    def test_missing_mkv_does_not_rename_an_mp4(self, popen):
        source = Path(server.temp_downloads_path) / "sample_raw.mp4"
        source.write_bytes(b"source file")
        server.download_progress["sample"] = {}
        popen.return_value = Mock(stdout=io.StringIO(), stderr=io.StringIO(), returncode=0)
        with patch("sys.platform", "win32"):
            server.perform_download("sample", WATCH_URL, "mkv", "720p",
                                    str(source.with_suffix("")), ["yt-dlp"])
        progress = server.download_progress["sample"]
        self.assertEqual(progress["status"], "error")
        self.assertEqual(progress["message"], "File not found after download")
        self.assertTrue(source.exists())
        self.assertFalse(source.with_suffix(".mkv").exists())

    def test_youtube_commands_enable_javascript_solver(self):
        url = "https://www.youtube.com/watch?v=jNQXAC9IVRw"

        command = build_yt_dlp_command(["yt-dlp", "--dump-json"], url, "tv")

        self.assertIn("--js-runtimes", command)
        self.assertIn("node", command)
        self.assertIn("--remote-components", command)
        self.assertIn("ejs:github", command)
        self.assertLess(command.index("--js-runtimes"), command.index(url))

    def test_non_youtube_commands_do_not_enable_youtube_solver(self):
        url = "https://media.w3.org/2010/05/sintel/trailer.mp4"

        command = build_yt_dlp_command(["yt-dlp", "--dump-json"], url)

        self.assertNotIn("--js-runtimes", command)
        self.assertNotIn("--remote-components", command)
        self.assertIn("--ignore-config", command)
        self.assertIn("--encoding", command)
        self.assertLess(command.index("--ignore-config"), command.index(url))

    def test_yt_dlp_failure_summary_preserves_reason_but_not_url(self):
        url = "https://example.com/private-video"
        stderr = f"WARNING: trying fallback\nERROR: Unsupported URL: {url}"

        summary = summarize_yt_dlp_failure(stderr, url)

        self.assertEqual(summary, "Unsupported URL: the provided URL")

    @patch("server.subprocess.run")
    def test_youtube_starts_with_the_default_client_selection(self, run):
        run.return_value = Mock(returncode=0, stdout="{}")
        url = "https://www.youtube.com/watch?v=YE7VzlLtp-4"

        _, client = run_yt_dlp_with_clients(["yt-dlp", "--dump-json"], url)

        self.assertIsNone(client)
        self.assertNotIn("--extractor-args", run.call_args.args[0])

    @patch("server.requests.get")
    @patch("server.subprocess.run")
    def test_video_info_reports_sign_in_when_public_preview_is_unavailable(self, run, get):
        run.return_value = Mock(
            returncode=1,
            stdout="",
            stderr="ERROR: [youtube] Sign in to confirm you’re not a bot.",
        )
        get.return_value = Mock(status_code=401)
        url = "https://www.youtube.com/watch?v=YE7VzlLtp-4"

        response = app.test_client().post("/video-info", json={"url": url})

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()["code"], "youtube_sign_in_required")
        self.assertEqual(response.get_json()["downloadUnavailable"]["watchUrl"], url)
        self.assertIn("requires sign-in", response.get_json()["message"])
        self.assertFalse(response.get_json()["retryable"])
        run.assert_called_once()

    @patch("server.requests.get", return_value=Mock(status_code=401))
    @patch("server.subprocess.Popen")
    @patch("server.subprocess.run")
    def test_blocked_job_preserves_recovery_and_forces_fresh_metadata(self, run, popen, get):
        url = "https://www.youtube.com/watch?v=gu1Ir1-SQKQ"
        run.return_value = Mock(returncode=0, stdout=json.dumps({
            "id": "gu1Ir1-SQKQ", "title": "Test song", "extractor": "youtube", "vcodec": "avc1", "acodec": "aac",
        }))
        client = app.test_client()
        first = client.post("/video-info", json={"url": url}).get_json()
        self.assertTrue(first["availableFormats"]["video"])
        entry = next(iter(server.video_cache.values()))
        for fmt in ("mp4", "mp3"):
            with self.subTest(fmt=fmt):
                server.download_progress["demo"] = {}
                popen.return_value = Mock(
                    stdout=io.StringIO("[download] 13.1% of 12MiB\n" + SIGN_IN_ERROR),
                    returncode=1,
                )
                server.perform_download("demo", url, fmt, None, "unused", ["yt-dlp"], cache_entry=entry)
                result = client.get("/download-progress/demo").get_json()
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["code"], "youtube_sign_in_required")
                self.assertEqual(result["downloadUnavailable"]["watchUrl"], url)
                self.assertEqual(result["progress"], 0)
                self.assertEqual(entry["info"]["title"], "Test song")
                self.assertFalse(entry["info"]["availableFormats"]["video"])
                self.assertFalse(entry["info"]["availableFormats"]["image"])
                self.assertEqual(client.post("/download", json={"url": url, "format": "png"}).status_code, 409)
                self.assertEqual(popen.call_args.kwargs["stderr"], server.subprocess.STDOUT)
                fresh = client.post("/video-info", json={"url": url}).get_json()
                self.assertNotIn("downloadUnavailable", fresh)
                self.assertTrue(fresh["availableFormats"]["video"])
                entry = next(iter(server.video_cache.values()))
        self.assertEqual(run.call_count, 3)
        self.assertEqual(popen.call_count, 2)

    @patch("server.requests.get")
    @patch("server.subprocess.run")
    def test_blocked_lookup_without_public_cover_disables_images(self, run, get):
        run.return_value = Mock(returncode=1, stdout="", stderr=SIGN_IN_ERROR)
        get.side_effect = [Mock(status_code=401), oembed_result(PUBLIC_COVER.replace("FQiMmwxM71w", "jNQXAC9IVRw")),
                           oembed_result("https://example.com/vi/FQiMmwxM71w/hqdefault.jpg")]
        client = app.test_client()
        for url in (WATCH_URL, "https://youtu.be/FQiMmwxM71w?t=2", "https://www.youtube.com/shorts/FQiMmwxM71w"):
            with self.subTest(url=url):
                response = client.post("/video-info", json={"url": url})
                self.assertEqual(response.status_code, 503)
                data = response.get_json()
                self.assertFalse(any(data["availableFormats"].values()))
                self.assertNotIn("thumbnail", data)
                self.assertEqual(data["downloadUnavailable"]["watchUrl"], WATCH_URL)
                for fmt in ("png", "jpg", "webp", "jpeg"):
                    blocked = client.post("/download", json={"url": url, "format": fmt})
                    self.assertEqual(blocked.status_code, 409)
                    self.assertNotIn("session_id", blocked.get_json())
        self.assertEqual(get.call_count, 3)
        for call in get.call_args_list:
            self.assertEqual(call.args, ("https://www.youtube.com/oembed",))
            self.assertEqual(call.kwargs["params"]["url"], WATCH_URL)
            self.assertFalse(call.kwargs["allow_redirects"])
        self.assertFalse(server.download_progress)

    @patch("server.subprocess.Popen")
    @patch("server.requests.get")
    @patch("server.subprocess.run")
    def test_public_png_works_during_sign_in_and_retry_restores_streams(self, run, get, popen):
        run.side_effect = [Mock(returncode=1, stdout="", stderr=SIGN_IN_ERROR), media_result()]
        source = io.BytesIO()
        Image.new("RGB", (64, 36), "blue").save(source, "JPEG")
        get.side_effect = [oembed_result(), Mock(status_code=200, content=source.getvalue())]
        client = app.test_client()
        response = client.post("/video-info", json={"url": RADIO_URL})
        self.assertEqual(response.status_code, 200)
        preview = response.get_json()
        self.assertEqual(preview["downloadUnavailable"]["watchUrl"], WATCH_URL)
        self.assertEqual(preview["thumbnail"], PUBLIC_COVER)
        self.assertEqual(preview["availableFormats"], dict(image=True, video=False, audio=False, captions=False))
        for fmt in ("jpg", "jpeg", "webp"):
            self.assertEqual(client.post("/download", json={"url": WATCH_URL, "format": fmt}).status_code, 409)

        def run_now(worker, *args):
            worker(*args)
            return Mock()

        with patch.object(server.download_executor, "submit", side_effect=run_now):
            start = client.post("/download", json={"url": "https://youtu.be/FQiMmwxM71w", "format": "png"})
        sid = start.get_json()["session_id"]
        progress = client.get(f"/download-progress/{sid}").get_json()
        self.assertEqual(progress["status"], "complete")
        self.assertEqual(progress["filename"], f"{sid}_Example song.png")
        with client.get("/get-file/" + progress["filename"]) as file:
            with Image.open(io.BytesIO(file.data)) as png:
                self.assertEqual((png.format, png.size), ("PNG", (64, 36)))
                png.verify()
        popen.assert_not_called()
        run.assert_called_once()
        self.assertIn("FQiMmwxM71w", server.youtube_access.recent)
        retry = client.post("/video-info", json={"url": WATCH_URL}).get_json()
        self.assertNotIn("downloadUnavailable", retry)
        self.assertTrue(retry["availableFormats"]["video"])
        self.assertTrue(retry["availableFormats"]["audio"])
        self.assertEqual(run.call_count, 2)

    @patch("server.subprocess.Popen")
    @patch("server.requests.get")
    @patch("server.subprocess.run")
    def test_late_rate_limit_replaces_streams_with_verified_png(self, run, get, popen):
        run.return_value = media_result()
        get.return_value = oembed_result()
        client = app.test_client()
        client.post("/video-info", json={"url": RADIO_URL})
        entry = next(iter(server.video_cache.values()))
        server.download_progress["late"] = {}
        popen.return_value = Mock(returncode=1, stdout=io.StringIO("ERROR: [youtube] HTTP Error 429"))
        server.perform_download("late", WATCH_URL, "mp4", None, "unused", ["yt-dlp"], cache_entry=entry)
        result = client.get("/download-progress/late").get_json()
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["code"], "youtube_rate_limited")
        self.assertEqual(result["availableFormats"], dict(image=True, video=False, audio=False, captions=False))
        self.assertEqual(result["thumbnail"], PUBLIC_COVER)
        self.assertEqual(entry["info"]["availableFormats"], result["availableFormats"])
        with patch.object(server.download_executor, "submit"):
            self.assertEqual(client.post("/download", json={"url": RADIO_URL, "format": "png"}).get_json()["status"], "started")

    @patch("server.subprocess.run")
    def test_incomplete_track_list_disables_images(self, run):
        client = app.test_client()
        for track in ({"acodec": "aac", "vcodec": "none"}, {"vcodec": "avc1", "acodec": "none"}):
            server.video_cache.clear()
            run.return_value = Mock(returncode=0, stdout=json.dumps({
                "id": "FQiMmwxM71w", "extractor": "youtube", "formats": [track],
            }))
            data = client.post("/video-info", json={"url": RADIO_URL}).get_json()
            self.assertFalse(data["availableFormats"]["image"])
            self.assertEqual(client.post("/download", json={"url": WATCH_URL, "format": "png"}).status_code, 409)

    @patch("server.requests.get")
    @patch("server.subprocess.run")
    def test_retry_rechecks_access_and_uses_cookie_file_added_after_sign_in(self, run, get):
        run.side_effect = [
            Mock(returncode=1, stdout="", stderr=SIGN_IN_ERROR),
            media_result(),
        ]
        client = app.test_client()
        first = client.post("/video-info", json={"url": RADIO_URL}).get_json()
        self.assertIn("downloadUnavailable", first)
        self.assertNotIn("--cookies", run.call_args.args[0])
        cookie_path = server.ROOT_DIR / "youtube_cookies.txt"
        cookie_path.touch()
        second = client.post("/video-info", json={"url": RADIO_URL}).get_json()
        self.assertTrue(second["availableFormats"]["video"])
        self.assertNotIn("downloadUnavailable", second)
        self.assertEqual(run.call_args.args[0][-3:], ["--cookies", str(cookie_path), WATCH_URL])
        client.post("/video-info", json={"url": WATCH_URL})
        self.assertEqual(run.call_count, 2)

    @patch("server.requests.get")
    @patch("server.subprocess.run")
    def test_unreadable_browser_cookies_hide_profile_details_and_downloads(self, run, get):
        run.return_value = Mock(returncode=1, stdout="", stderr="ERROR: could not find firefox cookies database in private-profile")
        response = app.test_client().post("/video-info", json={"url": RADIO_URL})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private-profile", response.get_data(as_text=True))
        self.assertFalse(response.get_json()["availableFormats"]["image"])
        get.assert_not_called()
        run.assert_called_once()

    @patch("server.subprocess.Popen")
    @patch("server.requests.get")
    @patch("server.subprocess.run")
    def test_real_image_conversion_only_after_complete_media_lookup(self, run, get, popen):
        run.return_value = media_result()
        client = app.test_client()
        client.post("/video-info", json={"url": RADIO_URL})
        source = io.BytesIO()
        Image.new("RGB", (64, 36), "green").save(source, "JPEG")
        for extension, encoding in (("png", "PNG"), ("jpg", "JPEG"), ("webp", "WEBP")):
            with self.subTest(extension=extension):
                get.side_effect = [
                    Mock(status_code=404, content=source.getvalue()),
                    Mock(status_code=200, content=b"not an image"),
                    Mock(status_code=200, content=source.getvalue()),
                ]
                # Run the worker synchronously to avoid polling or sleeping.
                def run_now(worker, *args):
                    worker(*args)
                    return Mock()

                with patch.object(server.download_executor, "submit", side_effect=run_now):
                    start = client.post("/download", json={"url": RADIO_URL, "format": extension})
                sid = start.get_json()["session_id"]
                progress = client.get(f"/download-progress/{sid}").get_json()
                self.assertEqual(progress["status"], "complete")
                self.assertEqual(progress["filename"], f"{sid}_Example song.{extension}")
                self.assertEqual(get.call_args.args[0], "https://i.ytimg.com/vi/FQiMmwxM71w/hqdefault.jpg")
                self.assertFalse(get.call_args.kwargs["allow_redirects"])
                with client.get("/get-file/" + progress["filename"]) as response:
                    self.assertEqual(len(response.data), progress["file_size_bytes"])
                    with Image.open(io.BytesIO(response.data)) as image:
                        self.assertEqual(image.format, encoding)
                        self.assertEqual(image.size, (64, 36))
                        image.verify()
        run.assert_called_once()
        popen.assert_not_called()

    @patch("server.requests.get")
    @patch("server.subprocess.run")
    def test_successful_youtube_extraction_keeps_download_options(self, run, get):
        url = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
        run.return_value = Mock(returncode=0, stdout=json.dumps({
            "id": "jNQXAC9IVRw", "title": "Public video", "extractor": "youtube", "vcodec": "avc1", "acodec": "aac",
        }))

        response = app.test_client().post("/video-info", json={"url": url})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["availableFormats"]["video"])
        self.assertNotIn("downloadUnavailable", response.get_json())
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
