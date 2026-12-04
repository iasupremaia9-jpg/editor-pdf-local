param(
    [string] $Executable = 'dist/Editor-de-PDF-Windows-x64.exe',
    [string] $Python = '.venv/Scripts/python.exe'
)
$ErrorActionPreference = 'Stop'
$source = (Resolve-Path -LiteralPath $Executable).Path
$pythonPath = (Resolve-Path -LiteralPath $Python).Path
$temporary = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ('editor-ci-' + [guid]::NewGuid()))
$target = Join-Path $temporary.FullName 'Editor-Teste.exe'
$stage = New-Item -ItemType Directory -Path (Join-Path $temporary.FullName '.Editor-Teste.exe.update-ci')
$updater = Join-Path $stage.FullName 'Editor-de-PDF-Windows-x64.exe'

try {
    [IO.File]::WriteAllText($target, 'Executavel anterior ficticio')
    Copy-Item -LiteralPath $source -Destination $updater
    Start-Process -FilePath $updater -ArgumentList ('--aplicar-atualizacao "' + $target + '"') -WindowStyle Hidden
    $expected = (Get-FileHash -LiteralPath $source).Hash
    $address = $null
    for ($attempt = 0; $attempt -lt 35; $attempt++) {
        $app = Get-Process -Name 'Editor-Teste' -ErrorAction SilentlyContinue | Where-Object {
            $_.Path -eq $target -and $_.MainWindowTitle -like 'Editor de PDF*'
        } | Select-Object -First 1
        if ($app) {
            foreach ($listener in (Get-NetTCPConnection -LocalAddress 127.0.0.1 -State Listen -OwningProcess $app.Id -ErrorAction SilentlyContinue)) {
                $candidate = "http://127.0.0.1:$($listener.LocalPort)"
                $marker = curl.exe --noproxy '*' --silent --fail --max-time 2 "$candidate/editor-health"
                if ($marker -eq 'editor-pdf-ocr') { $address = $candidate; break }
            }
        }
        if ($address) { break }
        Start-Sleep -Seconds 1
    }
    if (!$address) { throw 'O atualizador não reabriu a janela no mesmo caminho.' }
    if ((Get-FileHash -LiteralPath $target).Hash -ne $expected) { throw 'O executável atualizado não confere.' }
    Write-Output 'Substituição e reinício no mesmo caminho passaram.'
    & $pythonPath (Join-Path $PSScriptRoot 'testar-editor.py') $address
    if ($LASTEXITCODE -ne 0) { throw 'O teste de edição falhou.' }
} finally {
    Get-Process -Name 'Editor-Teste','Editor-de-PDF-Windows-x64' -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -in @($target,$updater) } |
        Stop-Process -Force -ErrorAction SilentlyContinue
}
