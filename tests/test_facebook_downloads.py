import unittest
from unittest.mock import Mock, patch

from server import app


class FacebookDownloadTests(unittest.TestCase):
    @patch("server.subprocess.run")
    def test_age_gated_facebook_video_returns_sign_in_guidance(self, run):
        run.return_value = Mock(
            returncode=1,
            stdout="",
            stderr=("WARNING: extractor warning\n"
                    "ERROR: [facebook] 1862552751837025: This video is age-restricted "
                    "and requires authentication. Use --cookies-from-browser or --cookies."),
        )
        url = "https://www.facebook.com/watch/?v=1862552751837025"

        for endpoint in ("/video-info", "/get-video-url"):
            with self.subTest(endpoint=endpoint):
                response = app.test_client().post(endpoint, json={"url": url})
                self.assertEqual(response.status_code, 403)
                result = response.get_json()
                self.assertEqual(result["code"], "facebook_sign_in_required")
                self.assertFalse(result["retryable"])
                self.assertIn("Facebook requires sign-in", result["message"])
                self.assertNotIn("--cookies", result["message"])

    @patch("server.subprocess.run")
    def test_other_facebook_errors_keep_their_own_reason(self, run):
        run.return_value = Mock(
            returncode=1,
            stdout="",
            stderr="ERROR: [facebook] 1862552751837026: Unable to download webpage: HTTP Error 503",
        )
        url = "https://www.facebook.com/watch/?v=1862552751837026"

        response = app.test_client().post("/video-info", json={"url": url})

        self.assertNotEqual(response.status_code, 403)
        self.assertIn("HTTP Error 503", response.get_json()["message"])
