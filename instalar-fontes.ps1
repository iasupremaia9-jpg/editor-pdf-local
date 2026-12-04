$ErrorActionPreference = 'Stop'
$source = 'https://raw.githubusercontent.com/googlefonts/roboto-2/main'
$folder = New-Item -ItemType Directory -Force (Join-Path $PSScriptRoot 'fonts')
$font = Join-Path $folder.FullName 'Roboto-Regular.ttf'
Invoke-WebRequest "$source/src/hinted/Roboto-Regular.ttf" -OutFile $font
if ((Get-FileHash -LiteralPath $font -Algorithm SHA256).Hash -ne '56A45233D29F11B4DFB86D248E921939D115778F87325E7AE8CC108383D6664D') {
    throw 'A fonte Roboto Regular não confere com a cópia esperada.'
}
Invoke-WebRequest "$source/LICENSE" -OutFile (Join-Path $folder.FullName 'Roboto-LICENSE.txt')
