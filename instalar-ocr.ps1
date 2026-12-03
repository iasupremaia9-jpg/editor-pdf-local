$ErrorActionPreference = 'Stop'
$folder = New-Item -ItemType Directory -Force (Join-Path $PSScriptRoot 'tessdata')
$source = 'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0'
foreach ($name in 'por.traineddata','eng.traineddata','LICENSE') {
    Invoke-WebRequest -Uri "$source/$name" -OutFile (Join-Path $folder.FullName $name)
}
