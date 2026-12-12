"""Build the matching yt-dlp plugin and Node helper for signed-out Railway requests."""

import hashlib
import io
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile


VERSION = "2.0.2"
SOURCE = f"https://codeload.github.com/Brainicism/bgutil-ytdlp-pot-provider/zip/refs/tags/{VERSION}"
SHA256 = "df68ee6210e4960757bceae298927fb2ebd4d5cd9d390f9ff3a8287b0d2d1054"
ROOT = Path(__file__).resolve().parents[1] / ".runtime" / "youtube-provider"


def build():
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
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--target", str(ROOT / "plugin"),
                    f"bgutil-ytdlp-pot-provider=={VERSION}"], check=True)


if __name__ == "__main__":
    build()
