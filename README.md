# MediaKeepa

MediaKeepa is a responsive web application for downloading and processing media:

- **Media Downloader** — inspect a supported URL and download video, audio, images, or captions with yt-dlp and FFmpeg.
- **Audio Separator** — separate an uploaded audio file into lossless Vocals and Music WAV stems. Uses BS-RoFormer when Modal is configured, with Demucs available on CPU.
- **Background Remover** — remove an image background and download a full-resolution transparent PNG. Uses Bria RMBG-2.0 when Modal is configured, with [U²-Net small](https://github.com/xuebinqin/U-2-Net) available on CPU.
- **MediaKeepa Compute** — connect Modal workspaces, monitor usage and apps, and manage routed workload bindings from a dedicated MediaKeepa page.

The React interface and Flask API share one origin. It works on desktop and mobile browsers, supports light and dark themes, and is served locally at `http://127.0.0.1:8080` by default.

For the complete operational snapshot, including the active GPU configuration, architecture, limits, routing behavior, benchmarks, and validation status, see [docs/CURRENT_STATE.md](docs/CURRENT_STATE.md).

## Quick start

```powershell
git submodule update --init modal-rotation
.\start-mediakeepa.ps1
```

The launcher starts:

- MediaKeepa UI and API: `http://127.0.0.1:8080`
- MediaKeepa Compute page: `http://127.0.0.1:8080/compute/`
- Internal Compute control plane: `http://127.0.0.1:8765`
- LAN/mobile access: the `http://<LAN-IP>:8080` address printed by the launcher

Stop both local services with:

```powershell
.\stop-mediakeepa.ps1
```

## Performance modes

Choose Economy or Fast directly on the MediaKeepa Compute page. Both use the multi-account Compute pool, keep `min_containers=0`, and scale fully to zero. Economy uses a 60-second idle window. Fast briefly keeps a recently used Audio Separator or Background Remover worker ready before scaling it down.

## Quality configuration

The speed improvements do not use weaker models or lossy output:

- Audio uses `model_bs_roformer_ep_317_sdr_12.9755.ckpt` and returns lossless WAV stems.
- Background removal uses `briaai/RMBG-2.0` and returns a lossless RGBA PNG at the uploaded image's original dimensions.
- The optimizations come from warm model containers, direct interactive routing, fewer redundant image encodes, and uncompressed ZIP packaging for already-uncompressed WAV files.

## Model setup

Audio weights are cached in the `mediakeepa-audio-models` Modal Volume.

RMBG-2.0 is gated. Accept its terms on Hugging Face, create a Modal secret named `MediaKeepa_backgroundremover` containing `HF_TOKEN`, and prefetch the weights if needed:

```powershell
.\.venv\Scripts\modal.exe run modal_background_remover.py::download_weights
```

The weights are cached in the `mediakeepa-background-remover` Modal Volume. The self-hosted RMBG-2.0 weights are non-commercial unless a separate Bria agreement applies.

## Frontend development

The production frontend is served from `spark-template/dist` by Flask. Rebuild it after changes under `spark-template/src`:

```powershell
Set-Location .\spark-template
npm install
npm run build
```

## YouTube downloads

Paste a watch, Shorts, or share link. A link containing a radio mix selects just the linked video. **Image** offers PNG, JPG, or WebP only when MediaKeepa detects both video and audio. **Video → MP4** uses FFmpeg to combine video and audio. Without FFmpeg, only MP4 streams that already include audio are eligible.

MediaKeepa uses yt-dlp with [JavaScript challenge support](https://github.com/yt-dlp/yt-dlp/wiki/EJS). On Windows, put Node.js 22 or newer, FFmpeg, and ffprobe on PATH or place their executables beside `yt-dlp.exe`. Other deployments can set `YT_DLP_JS_RUNTIME`, for example `node:/opt/node/bin/node`.

### If YouTube asks for sign-in

MediaKeepa.com checks for an [authorized backup copy](docs/YOUTUBE_BACKUP.md) if YouTube asks for verification or rate-limits the request. Without a matching copy, the page offers **Retry video and audio** and **Watch on YouTube**. If YouTube publishes a matching thumbnail, **Download PNG** saves the best available cover. Retrying checks video and audio again. Restrictions affecting two distinct video IDs within five minutes trigger a wider warning. This signal never changes the Railway region or disables other downloads.

YouTube can [challenge a server even for public videos](https://github.com/yt-dlp/yt-dlp/issues/15865). Try **Retry video and audio**. If a session is still required, configure it only on a private instance you control. Other users of that instance could use your session. [yt-dlp warns that using an account carries a risk of suspension](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies).

- **Cookie file** — Follow [yt-dlp’s YouTube export instructions](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies). Save only YouTube cookies in Netscape format as `youtube_cookies.txt` beside `server.py`, then click **Retry video and audio**. MediaKeepa checks the file again without a restart. Keep it private and out of source control.
- **Browser on the server** — With no cookie file present, you can explicitly enable yt-dlp’s `--cookies-from-browser` for individual YouTube videos. Use a dedicated profile signed in to YouTube. For example, start a stopped local instance from PowerShell with the following commands.

```powershell
$env:YT_COOKIES_FROM_BROWSER = "firefox"
.\start-mediakeepa.ps1 -MediaKeepaHost 127.0.0.1
```

Browser access is off by default. To disable it, remove the environment variable and restart. For private deployments, `YT_COOKIES_FILE` sets an alternate file path and takes precedence. `YT_COOKIES_B64` supplies a base64-encoded file at startup. File and browser sources are never passed together. Signing in on a separate device does not sign in the server.

## Technology

- React 19, TypeScript, Vite, Tailwind CSS
- Flask, Pillow, yt-dlp, FFmpeg
- Modal GPU workers and persistent Modal Volumes
- Bundled Modal-Rotation control plane for optional multi-workspace routing

## More documentation

- [Current operational state](docs/CURRENT_STATE.md)
- [Startup and operations](STARTUP.md)
- [MediaKeepa Compute account guide](docs/MEDIAKEEPA_COMPUTE.md)
- [Modal-Rotation integration](MODAL_ROTATION_INTEGRATION.md)
- [Railway production deployments](docs/RAILWAY.md)
- [Security policy](SECURITY.md)
