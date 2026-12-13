# MediaKeepa Desktop 1.3

## Open the app

Double-click **MediaKeepa** on the desktop or open it from the Start menu. The shortcut in this folder opens the same installed app on this PC. The installer is only needed to install or repair it.

After restarting Windows, open the shortcut as usual. MediaKeepa starts its own local service each time you open it. The installed runtime, media tools and models stay in `%LOCALAPPDATA%\Programs\MediaKeepa\App`. You can remove backgrounds and separate audio before Wi-Fi connects. You only need internet for setup and online media. The app does not launch automatically at sign-in.

## Install or repair

Close the desktop app and run **MediaKeepa Setup.exe**. For another Windows x64 computer, copy the setup file alone. Stay online through setup and allow at least 1.5 GB of free space plus room for your media. The installer contains the interface, a private [Python runtime](https://www.python.org/downloads/release/python-31411/), Python packages and the desktop launcher. It checks [WebView2](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution) and runs Microsoft's bootstrapper if necessary.

Setup downloads and verifies yt-dlp, Node.js, FFmpeg, FFprobe and two CPU models. It reuses matching files on repair. It installs under your own account, without a system-wide Python or Node installation. This personal build has no publisher signature. The adjacent SHA-256 file records the exact installer build.

## Use the three tools

- **Media Downloader** needs internet access. Paste a URL and choose a format. The desktop app uses your PC’s network and runs yt-dlp signed out. A site may still require sign-in or restrict a link. When YouTube makes only a public cover available, use **Download PNG** or **Retry video and audio**.
- **Audio Separator** runs the [UVR MDX-Net Inst HQ 3 model](https://github.com/TRvlvr/model_repo/releases/tag/all_public_uvr_models) on your CPU. It produces stereo 24-bit WAV files for vocals and music plus a ZIP. Processing time and results can differ from the hosted GPU version.
- **Background Remover** runs [BiRefNet Lite](https://huggingface.co/ZhengPeng7/BiRefNet_lite) on your CPU using the [ONNX model distributed by rembg](https://github.com/danielgatis/rembg/blob/main/rembg/sessions/birefnet_general_lite.py). Setup downloads the 224 MB model once and verifies its checksum. The [model license](source/BiRefNet-LICENSE.txt) is included in the app. MediaKeepa estimates the subject at 1024 × 1024, strengthens weak patches inside the subject and refines edges using the original image. Processing can take several seconds, especially on first use.

Version 1.3 keeps the 1.2 transparency mask. At soft edges, it samples nearby foreground and background colors to reduce halos when you place a cutout on a new background. The correction skips fully opaque and fully transparent pixels, existing translucent PNG pixels and areas without enough color information. It runs locally and needs no additional model.

Choose an image and select **Remove Background**. Click **Before** to fade the original background in or **After** to fade it out. The checkerboard shows transparent areas. **Download PNG** always saves the full-resolution transparent result, including when viewing **Before**. **New image** returns to the upload area.

Keep the window open until the download finishes. Press **Ctrl+J** to see downloads. Closing the app stops its local service and interrupts unfinished processing. Completed files in Downloads remain there. The website and the desktop app have separate recent links and theme preferences. The app uses its own WebView2 profile and temporary job directory under `%LOCALAPPDATA%\MediaKeepa Desktop`. These can remain after uninstall. If needed, use **Settings → Apps → Installed apps → MediaKeepa → Uninstall**.

## Rebuild

The desktop version shares MediaKeepa's shell and backend at commit `14c79e7` and has a separate Background Remover page. It does not auto-update from Railway or GitHub. The installer does not contain website credentials, browser cookies, a cloud administration service or your media library.

Install the frontend dependencies in `spark-template` and run `.\EXE\source\build.ps1` from PowerShell at the project root. The script uses Node.js, the project's Python venv, the Windows .NET Framework compiler and [NSIS](https://nsis.sourceforge.io/Download). The desktop frontend is built directly into a private staging directory under `.runtime\exe-build`. The optional `-ReuseStage` switch reuses an existing runtime and rebuilds the interface, launcher and application code. The source files and dependency list are in `EXE\source`. Versions, download sources and SHA-256 checks for the tools and models are in `prepare.py`. Updating them requires rebuilding and rerunning setup.

To test a fresh installation run `.\.venv\Scripts\python.exe EXE\source\smoke_test.py` from the project root. Add `--busy-port` to test startup when another app uses the preferred port. Add `--url` and a quoted video link for a full PNG, MP4 and MP3 download test. The smoke test uses a temporary profile and discards its outputs.

Run `.\.venv\Scripts\python.exe EXE\source\test_background.py` for offline tests of edge refinement, foreground protection, color fringes on light and dark backgrounds, existing transparency and photo orientation. Run `.\.venv\Scripts\python.exe EXE\source\test_preview.py` to check the installed preview and fonts in Chrome.

## Restore version 1.2

The [desktop-v1.2.0 tag](https://github.com/haroldscode-oss/MediaKeepa/tree/desktop-v1.2.0/EXE) contains the previous source, installer and SHA-256 checksum. Save any open results, close MediaKeepa and run that version of **MediaKeepa Setup.exe** to return to 1.2. Setup reuses matching local models.
