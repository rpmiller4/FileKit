$ErrorActionPreference='Stop'
$python = Join-Path $PSScriptRoot '.tools\session\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) {
    throw 'Run Setup-PhotoSession.ps1 first.'
}
& $python -I (Join-Path $PSScriptRoot 'Renew-Photos.py')
if ($LASTEXITCODE -ne 0) { throw 'Photo access is not confirmed. See the message above.' }
