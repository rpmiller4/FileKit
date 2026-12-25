# The PyPI wheel contains the executable. Install its matching source package for the session API.
$ErrorActionPreference='Stop'
$envDir = Join-Path $PSScriptRoot '.tools\session'
$python = Join-Path $envDir 'Scripts\python.exe'
if (!(Get-Command uv -ErrorAction SilentlyContinue)) { throw 'Install uv with winget install --id astral-sh.uv --exact' }
if (!(Test-Path -LiteralPath $python)) {
    uv venv --python 3.11 $envDir
    if ($LASTEXITCODE) { throw 'Could not make the private Python environment.' }
}
uv pip install --python $python 'git+https://github.com/icloud-photos-downloader/icloud_photos_downloader.git@7c6eb78437be996e15adb8716e23d187387dc518'
if ($LASTEXITCODE) { throw 'Could not install pinned icloudpd source library.' }
& $python -I -c "from pyicloud_ipd import PyiCloudService"
if ($LASTEXITCODE) { throw 'Session API unavailable.' }
