# Descarga yt-dlp, ffmpeg y deno de sus releases OFICIALES, en una versión fija, y comprueba el SHA-256 escrito aquí.
# La huella no se baja del mismo sitio que el programa: si ese sitio cayera en malas manos, cambiarían los dos.
# Resultado: %LOCALAPPDATA%\DescargadorDeVideos-build\herramientas  (+ licencias)
#
# Para cambiar de versión: actualizar la versión y su huella, y contrastar la huella nueva con la que publica el
# proyecto para esa versión (yt-dlp: la lista de sumas del release; gyan.dev: la suma junto al paquete; deno: la
# suma junto al zip). Se contrasta a mano, una vez; el script nunca las baja.
# Huellas de 2026-12-06, contrastadas así con cada proyecto.
. (Join-Path $PSScriptRoot 'huellas.ps1')

$VerYtDlp = @{ Version = '2026.10.26'; Sha256 = 'f5389d3698ecde4ef06f4e6b1ce0294fe9ac1396228c8990b8d3416d6d177a7d'
            Licencia = '7e12e5df4bae12cb21581ba157ced20e1986a0508dd10d0e8a4ab9a4cf94e85c' }
$VerFfmpeg = @{ Version = '9.0.2'; Sha256 = '60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba'
             Licencia = '8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903' }
$VerDeno = @{ Version = '2.9.8'; Sha256 = 'cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf'
           Licencia = 'f62497fffecc0852960c8d3e6934b9db86d16396e9b604072e923892cae3a588' }
# Tanda 72.1 (2026-12-09): huella contrastada con el SHA256SUMS del release de Codeberg; la de la licencia, con la
# del LICENSE que trae la wheel de PyPI. Sin actualizador propio: cambia con cada versión de Negi.
$VerGalleryDl = @{ Version = '1.32.22'; Sha256 = '93b935caee40296ce1d0a0498bd8cd711d9da77502e7c213bef2db6e1a9655b7'
                Licencia = '8177f97513213526df2cf6184d8ff986c675afb514d4e68a404010521b880643' }

$base = Join-Path $env:LOCALAPPDATA 'DescargadorDeVideos-build'
$descargas = Join-Path $base 'descargas'
$herramientas = Join-Path $base 'herramientas'
$licencias = Join-Path $base 'licencias'
foreach ($d in $descargas, $herramientas, $licencias) { New-Item -ItemType Directory -Force $d | Out-Null }
# Carpeta vacía: Expand-Archive -Force no borra restos de otra versión, y todo lo que quede aquí se empaqueta.
Remove-Item (Join-Path $herramientas '*') -Recurse -Force

# --- yt-dlp -------------------------------------------------------------
Write-Host "yt-dlp $($VerYtDlp.Version)"
$ytdlp = Join-Path $descargas 'yt-dlp.exe'
BajarVerificado "https://github.com/yt-dlp/yt-dlp/releases/download/$($VerYtDlp.Version)/yt-dlp.exe" $ytdlp $VerYtDlp.Sha256
Copy-Item $ytdlp $herramientas -Force
$licY = Join-Path $licencias 'yt-dlp-LICENSE.txt'
BajarVerificado "https://raw.githubusercontent.com/yt-dlp/yt-dlp/$($VerYtDlp.Version)/LICENSE" $licY $VerYtDlp.Licencia

# --- gallery-dl (tanda 72.1: respaldo para las fotos de X, TikTok y Bluesky) ---
Write-Host "gallery-dl $($VerGalleryDl.Version)"
$gdl = Join-Path $descargas 'gallery-dl.exe'
BajarVerificado "https://codeberg.org/mikf/gallery-dl/releases/download/v$($VerGalleryDl.Version)/gallery-dl.exe" $gdl $VerGalleryDl.Sha256
Copy-Item $gdl $herramientas -Force
$licG = Join-Path $licencias 'gallery-dl-LICENSE.txt'
BajarVerificado "https://raw.githubusercontent.com/mikf/gallery-dl/v$($VerGalleryDl.Version)/LICENSE" $licG $VerGalleryDl.Licencia

# --- ffmpeg (gyan.dev essentials) ----------------------------------------
Write-Host "ffmpeg $($VerFfmpeg.Version)"
$nombreF = "ffmpeg-$($VerFfmpeg.Version)-essentials_build"
$zipF = Join-Path $descargas "$nombreF.zip"
BajarVerificado "https://www.gyan.dev/ffmpeg/builds/packages/$nombreF.zip" $zipF $VerFfmpeg.Sha256
$extF = Join-Path $descargas 'ffmpeg'
if (Test-Path $extF) { Remove-Item $extF -Recurse -Force }
Expand-Archive $zipF $extF
$binF = Join-Path $extF "$nombreF\bin"
Copy-Item (Join-Path $binF 'ffmpeg.exe'), (Join-Path $binF 'ffprobe.exe') $herramientas -Force
$licF = Join-Path $licencias 'ffmpeg-LICENSE.txt'
Copy-Item (Join-Path $extF "$nombreF\LICENSE") $licF -Force
Verificar $licF $VerFfmpeg.Licencia

# --- deno ----------------------------------------------------------------
Write-Host "deno $($VerDeno.Version)"
$zipD = Join-Path $descargas "deno-$($VerDeno.Version).zip"
BajarVerificado "https://github.com/denoland/deno/releases/download/v$($VerDeno.Version)/deno-x86_64-pc-windows-msvc.zip" $zipD $VerDeno.Sha256
Expand-Archive $zipD $herramientas -Force
$licD = Join-Path $licencias 'deno-LICENSE.txt'
BajarVerificado "https://raw.githubusercontent.com/denoland/deno/v$($VerDeno.Version)/LICENSE.md" $licD $VerDeno.Licencia

Write-Host "`nListo. Herramientas en $herramientas"
Get-ChildItem $herramientas | ForEach-Object { '{0,-14} {1,8:N1} MB' -f $_.Name, ($_.Length / 1MB) }
