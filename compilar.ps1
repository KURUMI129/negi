# Genera salida\Negi-Setup.exe
#   1) herramientas oficiales verificadas  2) entorno de Python con huellas  3) ícono  4) pruebas  5) PyInstaller
#   6) Inno Setup
# Uso:  powershell -ExecutionPolicy Bypass -File compilar.ps1
$ErrorActionPreference = 'Stop'
$raiz = $PSScriptRoot
# Desde la carpeta del proyecto y con «python -I»: «python -m pip» busca primero en la carpeta actual, y un
# pip\__init__.py dejado en Descargas se ejecutaría en lugar del verdadero.
Set-Location $raiz
$build = Join-Path $env:LOCALAPPDATA 'DescargadorDeVideos-build'   # fuera de OneDrive
$salida = Join-Path $raiz 'salida'
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Falta Inno Setup 6:  winget install JRSoftware.InnoSetup --version 6.7.3' }

function Paso($t) { Write-Host "`n==> $t" -ForegroundColor Cyan }

Paso 'Herramientas (yt-dlp, ffmpeg, deno)'
# Siempre: lo ya bajado no se vuelve a bajar, pero sí se vuelve a comprobar su huella antes de empaquetarlo.
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $raiz 'empaquetado\binarios.ps1')
if ($LASTEXITCODE) { throw 'Falló la descarga o la huella de las herramientas' }

Paso 'Entorno de Python con huellas (pywebview, pythonnet, PyInstaller...)'
# Un entorno propio: lo que entra en Negi.exe sale solo de requisitos-pc.txt, con su versión y su SHA-256.
# pip no vuelve a revisar lo que ya está instalado, así que si cambia la lista el entorno se rehace desde cero.
# https://pip.pypa.io/en/stable/topics/secure-installs/  (--require-hashes, --no-deps, --only-binary)
$req = Join-Path $raiz 'empaquetado\requisitos-pc.txt'
$reqConstruir = Join-Path $raiz 'empaquetado\requisitos-construir.txt'
# --isolated solo ignora las variables PIP_* y el pip.ini del usuario: el global (C:\ProgramData\pip, donde cualquier
# usuario puede crear la carpeta) y el del entorno se seguirían leyendo. PIP_CONFIG_FILE igual a os.devnull («nul»,
# en minúsculas) apaga todos.  https://pip.pypa.io/en/stable/topics/configuration/#environment-variable
$env:PIP_CONFIG_FILE = 'nul'
$venv = Join-Path $build 'venv'
$py = Join-Path $venv 'Scripts\python.exe'
$marca = Join-Path $venv 'negi-requisitos.sha256'
$huellaLista = ((Get-FileHash $req -Algorithm SHA256).Hash + (Get-FileHash $reqConstruir -Algorithm SHA256).Hash)
if (-not (Test-Path $py) -or -not (Test-Path $marca) -or (Get-Content $marca -Raw).Trim() -ne $huellaLista) {
    if (Test-Path $venv) { Remove-Item $venv -Recurse -Force }
    & py -3.13 -I -m venv $venv
    if ($LASTEXITCODE) { throw 'No se pudo crear el entorno (hace falta Python 3.13 y el lanzador py).' }
    $pip = @('-I', '-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '--isolated', '--require-hashes',
             '--no-deps')
    # 1) setuptools (con huella) para construir proxy_tools, que solo existe como código fuente.
    & $py @pip --only-binary ':all:' -r $reqConstruir
    if ($LASTEXITCODE) { throw 'Falló setuptools: una huella no coincide o falta un paquete.' }
    # 2) Todo lo demás: solo paquetes ya compilados salvo proxy_tools, y sin entorno aislado (bajaría setuptools sin
    #    huella para construirlo).
    & $py @pip --only-binary ':all:' --no-binary 'proxy-tools' --no-build-isolation -r $req
    if ($LASTEXITCODE) { throw 'Falló la instalación: una huella no coincide o falta un paquete.' }
    [IO.File]::WriteAllText($marca, $huellaLista)
} else { Write-Host '  Ya está creado con la lista actual.' }

Paso 'Ícono'
& $py -I (Join-Path $raiz 'empaquetado\icono.py'); if ($LASTEXITCODE) { throw 'Falló el ícono' }

Paso 'Pruebas'
& $py -I -m pytest (Join-Path $raiz 'tests') -q -m 'not red' -p no:cacheprovider
if ($LASTEXITCODE) { throw 'Las pruebas fallaron: no se compila.' }

Paso 'PyInstaller'
& $py -I -m PyInstaller (Join-Path $raiz 'empaquetado\app.spec') --noconfirm --clean `
    --distpath (Join-Path $build 'dist') --workpath (Join-Path $build 'work')
if ($LASTEXITCODE) { throw 'Falló PyInstaller' }

Paso 'Instalador (Inno Setup)'
New-Item -ItemType Directory -Force $salida | Out-Null
Push-Location (Join-Path $raiz 'empaquetado')
try {
    & $iscc /Q "/DBuild=$build" "/DSalida=$salida" 'instalador.iss'
    if ($LASTEXITCODE) { throw 'Falló Inno Setup' }
} finally { Pop-Location }

$setup = Get-Item (Join-Path $salida 'Negi-Setup.exe')
# Huella para que la app verifique la actualización antes de instalarla.
$hash = (Get-FileHash $setup.FullName -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$($setup.FullName).sha256", "$hash  Negi-Setup.exe`n")
Write-Host ("`nListo: {0}  ({1:N1} MB)" -f $setup.FullName, ($setup.Length / 1MB)) -ForegroundColor Green
