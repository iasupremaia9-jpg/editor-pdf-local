$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
Push-Location $PSScriptRoot
try {
    & $python -m pip install -r requirements-desktop.txt
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & "$PSScriptRoot/instalar-ocr.ps1"
    & "$PSScriptRoot/instalar-fontes.ps1"
    $tlsPolicy = & $python -c "from pathlib import Path; import ssl; print(Path(ssl.__file__).with_name('codex-rejected-cas.pem'))"
    $tlsPackageArgs = @()
    if (Test-Path -LiteralPath $tlsPolicy -PathType Leaf) {
        $tlsPackageArgs = @('--add-data', "${tlsPolicy}:.")
    }
    $icon = Join-Path $PSScriptRoot 'build/editor.ico'
    New-Item -ItemType Directory -Force (Split-Path $icon) | Out-Null
    [IO.File]::WriteAllBytes($icon, [Convert]::FromBase64String((Get-Content -Raw 'editor.ico.b64')))
    & $python -m PyInstaller --icon $icon @tlsPackageArgs --noconfirm --onefile --windowed --name Editor-de-PDF-Windows-x64 --add-data "editor.html:." --add-data "fonts:fonts" --add-data "tessdata:tessdata" --add-data "LICENSE:." --collect-submodules fontTools.ttLib.tables --exclude-module pymupdf.layout --exclude-module onnxruntime --exclude-module numpy --exclude-module pandas --exclude-module PIL desktop.py
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
