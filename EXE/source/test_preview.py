"""Offline font, layout and crossfade tests for the installed stylesheet."""
import base64
import os
from pathlib import Path
import re
import subprocess
import tempfile

APP = Path(os.environ["LOCALAPPDATA"]) / "Programs/MediaKeepa/App"
DIST = APP / "spark-template/dist"
CHROME = Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"

# Exercise the rendered styles separately from the desktop profile. Seeking
# both transitions to the same instant avoids timing races on slow machines.
TEST = """
<!doctype html><meta charset="utf-8">
<style>__CSS__</style>
<div class="mk-compare">
  <div class="mk-checkerboard">
    <div class="mk-images" data-after="false">
      <img width="1500" height="2000" alt="">
      <img width="1500" height="2000" alt="" class="mk-cutout">
    </div>
  </div>
</div>
<output></output>
<script>
const pair = document.querySelector(".mk-images")
const [original, cutout] = pair.children
const checker = pair.parentElement
const report = document.querySelector("output")
const box = el => JSON.stringify(el.getBoundingClientRect())
const opacity = el => +getComputedStyle(el).opacity
function check(value, message) {
  if (!value) throw Error(message)
}
try {
  const fixture = 'data:image/svg+xml,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="2000"></svg>')
  for (const img of pair.children) img.src = fixture
  window.onload = async () => {
    const start = box(original)
    check(original.width > 0 && original.height > 0, 'empty original')
    check(opacity(original) === 1 && opacity(cutout) === 0, 'wrong initial state')
    check(getComputedStyle(pair).isolation === 'isolate', 'unisolated group')
    check(getComputedStyle(cutout).mixBlendMode === 'plus-lighter', 'wrong blend')
    check(getComputedStyle(checker).backgroundImage.includes('conic-gradient'), 'missing transparency grid')
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
    for (const after of [true, false, true, false]) {
      pair.dataset.after = String(after)
      const fades = pair.getAnimations({subtree: true})
      check(fades.length === (reduced ? 0 : 2), 'wrong transition count ' + fades.length)
      for (const fade of fades) {
        check(fade.transitionProperty === 'opacity', 'position animated')
        check(fade.effect.getTiming().duration === 400, 'unexpected duration')
        fade.pause()
      }
      if (!reduced) {
        for (const t of [100, 200, 300]) {
          for (const fade of fades) fade.currentTime = t
          const a = opacity(original), b = opacity(cutout)
          check(Math.abs(a + b - 1) < .002, 'foreground opacity drift')
          if (t === 200) check(Math.abs(a - .5) < .002, 'missed midpoint')
          check([original, cutout, checker].every(el => box(el) === start), 'preview shifted')
        }
        for (const fade of fades) fade.finish()
      }
      check(opacity(original) === Number(!after) && opacity(cutout) === Number(after), 'wrong layers')
    }
    check(getComputedStyle(document.body).fontFamily.startsWith('Inter,'), 'wrong family')
    for (const weight of [400, 500, 600, 700]) {
      const faces = await document.fonts.load(weight + ' 24px Inter', 'MediaKeepa')
      check(faces.length > 0 && faces.every(face => face.status === 'loaded' &&
        face.family === 'Inter' && Number(face.weight) === Math.min(weight, 600)), 'wrong Inter weight')
    }
    report.textContent = reduced ? "PASS local Inter, reduced motion" : "PASS local Inter, four fades"
  }
} catch (err) { report.textContent = err.message }
window.onerror = message => { report.textContent = message }
window.onunhandledrejection = event => { report.textContent = String(event.reason) }
</script>
"""


def run():
    index = (DIST / "index.html").read_text(encoding="utf-8")
    css_path, = re.findall(r'href="/(assets/[^"]+\.css)"', index)
    css = (DIST / css_path).read_text(encoding="utf-8")
    for font in set(re.findall(r'url\(/(assets/inter-[^()]+\.woff2)\)', css)):
        data = base64.b64encode((DIST / font).read_bytes()).decode("ascii")
        css = css.replace("url(/" + font + ")", "url(data:font/woff2;base64," + data + ")")
    with tempfile.TemporaryDirectory() as folder:
        page = Path(folder) / "preview.html"
        page.write_text(TEST.replace("__CSS__", css), encoding="utf-8")
        for mode in ("no-preference", "reduce"):
            command = [str(CHROME), "--headless=new", "--no-first-run", "--no-default-browser-check",
                       "--user-data-dir=" + str(Path(folder) / mode), "--virtual-time-budget=5000", "--dump-dom"]
            if mode == "reduce":
                command.append("--force-prefers-reduced-motion")
            output = subprocess.run([*command, page.as_uri()], capture_output=True, timeout=45,
                                    creationflags=subprocess.CREATE_NO_WINDOW, check=True)
            result = re.search(r"<output>([^<]*)</output>", output.stdout.decode("utf-8"))
            assert result and result[1].startswith("PASS"), result[1] if result else "no test report"
            print(result[1])


if __name__ == "__main__":
    run()
