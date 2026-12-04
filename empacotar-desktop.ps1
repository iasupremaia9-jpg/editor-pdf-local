$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
Push-Location $PSScriptRoot
try {
    & $python -m pip install -r requirements-desktop.txt
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & "$PSScriptRoot/instalar-ocr.ps1"
    & $python -m PyInstaller --noconfirm --onefile --windowed --name Editor-de-PDF-Windows-x64 --add-data "editor.html:." --add-data "tessdata:tessdata" --add-data "LICENSE:." --collect-submodules fontTools.ttLib.tables --exclude-module pymupdf.layout --exclude-module onnxruntime --exclude-module numpy --exclude-module pandas --exclude-module PIL desktop.py
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
