"""Build-time assembly from an explicit allowlist. Never package a checkout or user profile."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
from urllib.request import urlopen

SRC = Path(__file__).resolve().parent
PROJECT = SRC.parents[1]
CACHE = PROJECT / ".runtime/exe-build"
OUT = Path(sys.argv[1]).resolve()
CACHE.mkdir(exist_ok=True, parents=True)
OUT.mkdir(parents=True)
archives = {
    "python.zip": ("https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip",
                   "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"),
    "webview2.zip": ("https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.4370.26/microsoft.web.webview2.1.0.4370.26.nupkg",
                     "1c0dacac84b70109b3fd42f90c53a0ba942abc3a87590d7a4e0ccd86e4a06cf4"),
    "nsis-3.13.zip": ("https://downloads.sourceforge.net/project/nsis/NSIS%203/3.13/nsis-3.13.zip",
                      "ba63dffc4410ee89193e1cb5a41989991bd77c61068da17e3156d136b7b0b3d8"),
}


def retrieve(name, url):
    path = CACHE / name
    if not path.is_file():
        with urlopen(url, timeout=90) as response:
            data = response.read()
        path.write_bytes(data)
    return path


for name, (url, digest) in archives.items():
    path = retrieve(name, url)
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Unverified archive {name}")
retrieve("wvsetup.exe", "https://go.microsoft.com/fwlink/p/?LinkId=2124703")
with zipfile.ZipFile(CACHE / "nsis-3.13.zip") as z:
    z.extractall(CACHE)
with zipfile.ZipFile(CACHE / "python.zip") as z:
    z.extractall(OUT / "python")
(OUT / "python/python314._pth").write_text("python314.zip\n.\n..\n../site\n", encoding="ascii")
with zipfile.ZipFile(CACHE / "webview2.zip") as z:
    for name in ("lib/net462/Microsoft.Web.WebView2.Core.dll", "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
                 "runtimes/win-x64/native/WebView2Loader.dll", "NOTICE.txt", "LICENSE.txt"):
        (OUT / Path(name).name).write_bytes(z.read(name))

pip = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--quiet", "--no-compile",
       "--no-deps", "--only-binary=:all:", "--python-version", "3.14", "--platform", "win_amd64",
       "--implementation", "cp", "--abi", "cp314", "--target"]
subprocess.run([*pip, str(OUT / "site"), "-r", str(SRC / "requirements.lock")], check=True)
vc = OUT.parent / "msvc"
subprocess.run([*pip, str(vc), "msvc-runtime==14.51.36231"], check=True)
for file in (vc / "Scripts").glob("*.dll"):
    shutil.copy2(file, OUT / "python")
shutil.copy2(next(vc.glob("*.dist-info/licenses/LICENSE")), OUT / "VC-LICENSE.txt")
