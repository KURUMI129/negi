# Funciones de binarios.ps1: bajar un archivo y comprobar que su SHA-256 es el escrito en el script.
# Aparte para que las pruebas (tests/test_empaquetado.py) las usen sin bajar nada.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Bajar([string]$url, [string]$destino) {
    Write-Host "  Descargando $url"
    Invoke-WebRequest -Uri $url -OutFile $destino -UseBasicParsing -UserAgent 'DescargadorDeVideos-build'
}

# Si la huella no coincide, borra el archivo y detiene la compilación.
function Verificar([string]$archivo, [string]$esperado) {
    $esperado = $esperado.Trim().ToLower()
    $real = (Get-FileHash -LiteralPath $archivo -Algorithm SHA256).Hash.ToLower()
    if ($real -ne $esperado) {
        Remove-Item -LiteralPath $archivo -Force
        throw "La huella SHA-256 de $(Split-Path $archivo -Leaf) NO coincide. Archivo borrado. (esperado $esperado, real $real)"
    }
    Write-Host "  OK  $(Split-Path $archivo -Leaf)  sha256 verificado"
}

# Baja solo si falta o no coincide, y verifica siempre.
function BajarVerificado([string]$url, [string]$destino, [string]$esperado) {
    $listo = (Test-Path -LiteralPath $destino) -and
        ((Get-FileHash -LiteralPath $destino -Algorithm SHA256).Hash -eq $esperado.ToUpper())
    if (-not $listo) { Bajar $url $destino }
    Verificar $destino $esperado
}
