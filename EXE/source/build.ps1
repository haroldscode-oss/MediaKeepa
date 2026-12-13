[CmdletBinding()]
param([string]$Python, [switch]$ReuseStage)
$ErrorActionPreference = 'Stop'
$exe = Split-Path $PSScriptRoot -Parent
$root = Split-Path $exe -Parent
if (-not $Python) { $Python = Join-Path $root '.venv\Scripts\python.exe' }
$build = Join-Path $root '.runtime\exe-build'
$stageFile = Join-Path $build 'latest.txt'
$setup = Join-Path $exe 'MediaKeepa Setup.exe'
if ($ReuseStage) {
    $stage = (Get-Content -LiteralPath $stageFile -Raw).Trim()
    if (-not $stage.StartsWith("$build\stage-") -or -not (Test-Path -LiteralPath "$stage\python\python.exe")) {
        throw 'Build a new stage first.'
    }
} else {
    $stage = Join-Path $build ("stage-" + [guid]::NewGuid().ToString('N') + '\App')
    & $Python "$PSScriptRoot\stage.py" $stage
    if ($LASTEXITCODE) {throw 'Staging failed.'}
    Set-Content -LiteralPath $stageFile -Value $stage -Encoding UTF8
}

foreach ($name in 'desktop.py','local_audio.py','local_background.py','BiRefNet-LICENSE.txt','prepare.py') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $stage -Force
}
foreach ($name in 'server.py','youtube_originals.py') {
    Copy-Item -LiteralPath (Join-Path $root $name) -Destination $stage -Force
}
$node = Join-Path $root 'node.exe'
if (-not (Test-Path -LiteralPath $node)) { $node = (Get-Command node.exe -CommandType Application).Source }
& $node "$PSScriptRoot\build-ui.mjs" $stage
if ($LASTEXITCODE) {throw 'Desktop frontend compilation failed.'}

foreach ($file in @("$build\wvsetup.exe", "$stage\WebView2Loader.dll", "$stage\python\msvcp140.dll", "$stage\python\python.exe")) {
    $signature = Get-AuthenticodeSignature -LiteralPath $file
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O=(Microsoft Corporation|Python Software Foundation),') {
        throw "Invalid publisher signature for $file"
    }
}

# Package the existing MediaKeepa logo as a multi-resolution Windows icon.
Add-Type -AssemblyName System.Drawing
$logo = [System.Drawing.Image]::FromFile("$root\branding\MediaKeepa.png")
$ico = "$build\MediaKeepa.ico"
$writer = [System.IO.BinaryWriter]::new([System.IO.File]::Create($ico))
try {
    $sizes = @(16,24,32,48,64,128,256)
    $writer.Write([uint16]0); $writer.Write([uint16]1); $writer.Write([uint16]$sizes.Length)
    $offset = 6 + 16 * $sizes.Length
    $data = [System.IO.MemoryStream]::new()
    foreach ($size in $sizes) {
        $bitmap = [System.Drawing.Bitmap]::new($logo, $size, $size)
        $stream = [System.IO.MemoryStream]::new()
        $bitmap.Save($stream, [System.Drawing.Imaging.ImageFormat]::Png)
        $writer.Write([byte]($size % 256)); $writer.Write([byte]($size % 256))
        $writer.Write([uint16]0); $writer.Write([uint16]1); $writer.Write([uint16]32)
        $writer.Write([uint32]$stream.Length); $writer.Write([uint32]$offset)
        $offset += $stream.Length
        $stream.WriteTo($data)
        $bitmap.Dispose(); $stream.Dispose()
    }
    $writer.Write($data.ToArray())
    $data.Dispose()
    $panel = [System.Drawing.Bitmap]::new(164,314,[System.Drawing.Imaging.PixelFormat]::Format24bppRgb)
    $g = [System.Drawing.Graphics]::FromImage($panel)
    $g.Clear([System.Drawing.Color]::FromArgb(244,240,255))
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.DrawImage($logo, 22,84,120,120)
    $g.Dispose()
    $panel.Save("$build\wizard.bmp",[System.Drawing.Imaging.ImageFormat]::Bmp)
    $panel.Dispose()
} finally { $writer.Dispose(); $logo.Dispose() }

$compiler = "$env:SystemRoot\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
& $compiler /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 "/win32icon:$ico" "/win32manifest:$PSScriptRoot\MediaKeepa.manifest" "/out:$stage\MediaKeepa.exe" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "/reference:$stage\Microsoft.Web.WebView2.Core.dll" "/reference:$stage\Microsoft.Web.WebView2.WinForms.dll" "$PSScriptRoot\MediaKeepa.cs"
if ($LASTEXITCODE) {throw 'Desktop compilation failed.'}
$candidate = Join-Path $build 'MediaKeepa Setup.exe'
& "$build\nsis-3.13\makensis.exe" /V2 "/DSTAGE=$stage" "/DBUILD=$build" "/DOUTPUT=$candidate" "$PSScriptRoot\installer.nsi"
if ($LASTEXITCODE) {throw 'Installer compilation failed.'}
Copy-Item -LiteralPath $candidate -Destination $setup -Force
$hash = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash
Set-Content -LiteralPath "$setup.sha256" -Encoding Ascii -Value "$hash  MediaKeepa Setup.exe"
Write-Output "Ready: $setup"
