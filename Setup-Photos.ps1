# Windows x64. Check only unless -InstallMissing is supplied.
[CmdletBinding()]
param([switch]$InstallMissing)
$ErrorActionPreference = 'Stop'
$version = '1.36.2'
$expected = '41a3767accdb72d336faa0ef61c1739fd309c6cd1b0ea0f44ba598df3398349f'
$name = "icloudpd-$version-windows-amd64.exe"
$url = "https://github.com/icloud-photos-downloader/icloud_photos_downloader/releases/download/v$version/$name"
$folder = Join-Path $PSScriptRoot '.tools'
$binary = Join-Path $folder $name
function Assert-DownloaderHash([string]$Path) {
    if ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $expected) {
        throw "Unexpected checksum for $Path. Stopping without executing it."
    }
}
$rclone = Get-Command rclone.exe -CommandType Application -ErrorAction SilentlyContinue
if (!$rclone -and $InstallMissing) {
    if (!(Get-Command winget.exe -ErrorAction SilentlyContinue)) { throw 'Windows App Installer (winget) is required for rclone installation.' }
    winget.exe install --id Rclone.Rclone --exact --source winget
    if ($LASTEXITCODE -ne 0) { throw 'rclone installation failed.' }
    $rclone = Get-Command rclone.exe -CommandType Application -ErrorAction SilentlyContinue
}
if ($rclone) { Write-Output "rclone found at $($rclone.Source)" }
else { Write-Warning 'rclone missing from PATH. Reopen PowerShell after installation.' }
$existing = Get-Command icloudpd.exe -CommandType Application -ErrorAction SilentlyContinue
if (!(Test-Path -LiteralPath $binary) -and $existing) {
    Write-Output "Existing icloudpd found at $($existing.Source). Version and hash unverified. No replacement made."
    return
}
if (!(Test-Path -LiteralPath $binary)) {
    if (!$InstallMissing) { Write-Warning 'icloudpd missing. Use -InstallMissing to install locally.'; return }
    if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString() -ne 'X64') { throw 'This pinned download requires Windows x64.' }
    New-Item -ItemType Directory -Path $folder -Force | Out-Null
    $tempFile = Join-Path $folder ([guid]::NewGuid().ToString()+'.part')
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $tempFile
        Assert-DownloaderHash $tempFile
        [IO.File]::Move($tempFile,$binary)
    } finally {
        if (Test-Path -LiteralPath $tempFile) { Remove-Item -LiteralPath $tempFile }
    }
}
Assert-DownloaderHash $binary
Write-Output "Verified icloudpd $version at $binary"
