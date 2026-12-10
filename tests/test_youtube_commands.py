import atexit
import json
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

_test_downloads = tempfile.TemporaryDirectory(prefix="mediakeepa-youtube-test-")
atexit.register(_test_downloads.cleanup)
os.environ.setdefault("MEDIAKEEPA_TEMP_DOWNLOADS_DIR", _test_downloads.name)

from server import app, build_yt_dlp_command, run_yt_dlp_with_clients, summarize_yt_dlp_failure


class YouTubeCommandTests(unittest.TestCase):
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
        self.assertIn("requires sign-in", response.get_json()["message"])
        self.assertFalse(response.get_json()["retryable"])
        run.assert_called_once()

    @patch("server.requests.get")
    @patch("server.subprocess.run")
    def test_public_youtube_preview_when_extractor_requires_sign_in(self, run, get):
        run.return_value = Mock(
            returncode=1, stdout="", stderr="ERROR: [youtube] Sign in to confirm you’re not a bot."
        )
        thumbnail = "https://i.ytimg.com/vi/YE7VzlLtp-4/hqdefault.jpg"
        get.return_value = Mock(status_code=200)
        get.return_value.json.return_value = {
            "type": "video", "title": "Big Buck Bunny", "author_name": "Blender",
            "thumbnail_url": thumbnail,
        }
        watch_url = "https://www.youtube.com/watch?v=YE7VzlLtp-4"

        for url in (watch_url, "https://youtu.be/YE7VzlLtp-4?t=2", "https://www.youtube.com/shorts/YE7VzlLtp-4"):
            with self.subTest(url=url):
                response = app.test_client().post("/video-info", json={"url": url})
                self.assertEqual(response.status_code, 200)
                data = response.get_json()
                self.assertEqual(data["title"], "Big Buck Bunny")
                self.assertEqual(data["thumbnail"], thumbnail)
                self.assertEqual(data["uploader"], "Blender")
                self.assertFalse(any(data["availableFormats"].values()))
                self.assertEqual(data["downloadUnavailable"]["watchUrl"], watch_url)
                self.assertEqual(get.call_args.args[0], "https://www.youtube.com/oembed")
                self.assertEqual(get.call_args.kwargs["params"]["url"], watch_url)

    @patch("server.requests.get")
    @patch("server.subprocess.run")
    def test_successful_youtube_extraction_keeps_download_options(self, run, get):
        url = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
        run.return_value = Mock(returncode=0, stdout=json.dumps({
            "id": "jNQXAC9IVRw", "title": "Public video", "extractor": "youtube",
        }))

        response = app.test_client().post("/video-info", json={"url": url})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["availableFormats"]["video"])
        self.assertNotIn("downloadUnavailable", response.get_json())
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
