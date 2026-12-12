"""Build the matching yt-dlp plugin and Node helper for signed-out Railway requests."""

import hashlib
import io
import os
import platform
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile


VERSION = "2.0.2"
SOURCE = f"https://codeload.github.com/Brainicism/bgutil-ytdlp-pot-provider/zip/refs/tags/{VERSION}"
SHA256 = "df68ee6210e4960757bceae298927fb2ebd4d5cd9d390f9ff3a8287b0d2d1054"
ROOT = Path(__file__).resolve().parents[1] / ".runtime" / "youtube-provider"
NODE_VERSION = "24.24.0"
NODE_SHA256 = {
    "x64": "e18f625c59096773a08eabc889e41a9b44a265478ca3ad36441b66f8216dde17",
    "arm64": "1d72b6c0f94bed300f455af7a57c373b1b899cf6768c51176b336a200db5de31",
}


def install_node():
    # The Nixpacks nodejs_22 snapshot ships 22.10, before stable --permission.
    arch = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    name = f"node-v{NODE_VERSION}-linux-{arch}"
    with urlopen(f"https://nodejs.org/dist/v{NODE_VERSION}/{name}.tar.xz", timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != NODE_SHA256[arch]:
        raise ValueError("Unexpected Node.js archive checksum")
    node = ROOT / "bin/node"
    node.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as archive:
        with archive.extractfile(f"{name}/bin/node") as src, node.open("wb") as out:
            shutil.copyfileobj(src, out)
    node.chmod(0o755)
    os.environ["PATH"] = f"{node.parent}{os.pathsep}{os.environ['PATH']}"
    subprocess.run([node, "--permission", "--version"], check=True)


def build():
    install_node()
    with urlopen(SOURCE, timeout=45) as response:
        source = response.read()
    if hashlib.sha256(source).hexdigest() != SHA256:
        raise ValueError("Unexpected YouTube provider source checksum")

    server = ROOT / "server"
    prefix = f"bgutil-ytdlp-pot-provider-{VERSION}/server/"
    with ZipFile(io.BytesIO(source)) as archive:
        for name in archive.namelist():
            if not name.startswith(prefix) or name.endswith("/"):
                continue
            path = (server / name[len(prefix):]).resolve()
            if not path.is_relative_to(server):
                raise ValueError("Invalid archive path")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read(name))

    subprocess.run(["npm", "ci", "--include=dev", "--ignore-scripts", "--no-audit", "--no-fund"],
                   cwd=server, check=True)
    subprocess.run(["node", "node_modules/typescript/bin/tsc"], cwd=server, check=True)
    cache = ROOT / "cache"
    (cache / "bgutil-ytdlp-pot-provider").mkdir(parents=True, exist_ok=True)
    subprocess.run(["node", "--permission", f"--allow-fs-read={server}", f"--allow-fs-read={cache}",
                    "build/generate_once.js", "--version"], cwd=server, check=True,
                   env={"PATH": os.environ["PATH"], "XDG_CACHE_HOME": str(cache)})
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--target", str(ROOT / "plugin"),
                    f"bgutil-ytdlp-pot-provider=={VERSION}"], check=True)


if __name__ == "__main__":
    build()
