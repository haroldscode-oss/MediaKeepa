# YouTube backup copies

When YouTube asks the server to verify that it is human or returns a rate limit, MediaKeepa checks for a matching MP4. It checks during the initial lookup and if a download fails after a successful preview. This works only for videos supplied in advance. It does not move Railway traffic, sign into an account or save visitor downloads for reuse.

## Configure a catalog

1. Use a dedicated directory on the web worker, outside the repository, public directories and temporary downloads. Give the worker read-only access. Every file in this directory must be approved for public download.
2. Put each original there as `<11-character YouTube video ID>.mp4` with the exact capitalization. Verify the ID against the actual footage. MediaKeepa checks for audio and video tracks with ffprobe, but only the operator can confirm the content matches. Avoid symlinks. Set a title in the MP4 metadata if desired.
3. Set `MEDIAKEEPA_YOUTUBE_ORIGINALS_DIR` to the absolute directory path in the worker environment. Install FFmpeg and ffprobe together. Restart the worker after changing the environment. Leave the variable unset to disable the catalog.

The worker checks the file again before preparing each download. Only video and audio formats are offered for backup copies. A fresh lookup checks YouTube again. A successful backup transfer does not clear the YouTube restriction warning.

## Verify the switch

Run `python -m unittest discover -s tests -p test_youtube_originals.py -v` with FFmpeg and ffprobe available. The tests create a temporary clip with a tone, simulate the upstream errors, download through the application routes and inspect the delivered tracks. No real YouTube connection or catalog is needed for the test.

In the live application, a successful switch shows **Authorized backup copy** and returns `source: "original"` in the lookup or job progress. Without a matching copy, the API returns `downloadUnavailable` and the page offers **Retry video and audio** and **Watch on YouTube**. When YouTube’s public oEmbed response identifies a matching thumbnail, the page also offers **Download PNG**. This works both at lookup and after a refused transfer. Retrying checks video and audio again even when a preview is cached.
