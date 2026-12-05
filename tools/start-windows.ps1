$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$runtime = Join-Path $root '.python-3.13.12-amd64'
$python = Join-Path $runtime 'python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $local = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($local -and $local.Source -notlike '*\Microsoft\WindowsApps\*') {
        & $local.Source -c 'import sys; sys.exit(sys.version_info < (3,10))'
        if ($LASTEXITCODE -eq 0) { $python = $local.Source }
    }
}
if (-not (Test-Path -LiteralPath $python)) {
    if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -and $env:PROCESSOR_ARCHITEW6432 -ne 'AMD64') {
        throw 'Install Python 3.10+ for your PC, then run python start.py.'
    }
    Write-Host 'Downloading the portable Windows Python runtime from python.org (first use only).'
    $stage = Join-Path $root ('.python-stage-' + [guid]::NewGuid().ToString('N'))
    $archive = Join-Path $stage 'python.zip'
    $unpacked = Join-Path $stage 'runtime'
    New-Item -ItemType Directory -Path $stage | Out-Null
    try {
        $url = 'https://www.python.org/ftp/python/3.13.12/python-3.13.12-embed-amd64.zip'
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $archive
        $expected = '76F238F606250C87C6BEAC75DCCD35EE99070A13490555936ABB6CB64ECCE3D0'
        if ((Get-FileHash -LiteralPath $archive).Hash -ne $expected) { throw 'Python download checksum mismatch.' }
        Expand-Archive -LiteralPath $archive -DestinationPath $unpacked
        Move-Item -LiteralPath $unpacked -Destination $runtime
    } finally {
        $resolved = (Resolve-Path -LiteralPath $stage).Path
        if ((Split-Path -Parent $resolved) -eq $root -and (Split-Path -Leaf $resolved) -match '^\.python-stage-[a-f0-9]{32}$') {
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
}
& $python -X utf8 (Join-Path $root 'start.py')
exit $LASTEXITCODE
