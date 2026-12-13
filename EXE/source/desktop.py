"""Local-only adapter. No credentials, deployed services or shared temp files."""
from functools import lru_cache
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading


ROOT = Path(__file__).resolve().parent


class QuietProcess(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
        super().__init__(*args, **kwargs)


@lru_cache(maxsize=1)
def background_model():
    import onnxruntime as ort
    from prepare import FILES, valid
    path = ROOT / "u2netp.onnx"
    if not valid(path, FILES["Background"][1]):
        raise RuntimeError("Reinstall MediaKeepa to restore the background model.")
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(4, os.cpu_count() or 2)
    return ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])


def main():
    # Only the bootstrap handshake is sent to the parent. Discard verbose web logs
    # containing pasted URLs, file paths or ephemeral media links.
    handshake = sys.stdout
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
    os.chdir(ROOT)
    subprocess.Popen = QuietProcess
    data = Path(os.environ["LOCALAPPDATA"]) / "MediaKeepa Desktop"
    cache = data / "Jobs"
    cache.mkdir(parents=True, exist_ok=True)
    if cache.is_junction() or cache.is_symlink() or data.is_junction() or data.is_symlink():
        raise RuntimeError("The application data directory must be local.")
    for key in list(os.environ):
        if key.startswith(("YT_", "RAILWAY_", "MEDIAKEEPA_", "AUDIO_SEPARATOR_", "BACKGROUND_REMOVER_", "MODAL_")):
            del os.environ[key]

    # Reserve the endpoint before importing the server so its origin always
    # matches WebView2, even when another program took the usual port at boot.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        listener.bind(("127.0.0.1", 48573))
    except OSError:
        listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    host = f"127.0.0.1:{port}"
    origin = "http://" + host
    os.environ.update(
        PATH=str(ROOT) + os.pathsep + os.environ.get("PATH", os.defpath),
        MEDIAKEEPA_TEMP_DOWNLOADS_DIR=str(cache), MEDIAKEEPA_YOUTUBE_GUEST_ONLY="1",
        AUDIO_SEPARATOR_BACKEND="local", BACKGROUND_REMOVER_BACKEND="local",
        AUDIO_SEPARATOR_MODEL_DIR=str(ROOT), YT_DLP_GUEST_CLIENTS="", YT_DLP_REMOTE_COMPONENT="",
        PORT=str(port), ALLOWED_ORIGINS=origin, DEV_HOST_IP="127.0.0.1",
        PYTHONUTF8="1",
    )
    from waitress import create_server
    import local_audio
    import server

    def separate(job_id, path):
        server.update_audio_separator_job(job_id, message="Separating vocals and music on this PC...")
        return local_audio.separate(job_id, path, server)

    server.run_local_audio_separation = separate
    server.get_cpu_background_remover_session = background_model
    key = secrets.token_hex(32)

    def private_api(environ, start_response):
        path = environ.get("PATH_INFO", "")
        token = environ.get("HTTP_X_MEDIAKEEPA_SESSION", "")
        if (environ.get("HTTP_HOST") != host or
                environ.get("HTTP_ORIGIN", origin) != origin or
                not secrets.compare_digest(token.encode("latin1"), key.encode("ascii")) or
                path.startswith("/compute") or "\\" in path or ".." in path.split("/")):
            start_response("403 Forbidden", [("Content-Type", "text/plain")])
            return [b"Open the MediaKeepa desktop application."]
        return server.app(environ, start_response)

    httpd = create_server(private_api, sockets=[listener], threads=8,
                          max_request_body_size=55 * 1024 * 1024)
    threading.Thread(target=server.cleanup_old_files, daemon=True).start()
    print(httpd.effective_port, key, file=handshake, flush=True)
    httpd.run()


if __name__ == "__main__":
    main()
