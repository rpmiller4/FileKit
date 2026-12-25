$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
.\Setup-Photos.ps1
$exe = Join-Path $PSScriptRoot '.tools\icloudpd-1.36.2-windows-amd64.exe'
if (!(Test-Path $exe)) { throw 'Install the pinned downloader with Setup-Photos.ps1 -InstallMissing.' }
$privateDir = Join-Path $PSScriptRoot 'state\photos'
$sessionName = 'cookies-' + [guid]::NewGuid().ToString('N')
$cookiePath = Join-Path $privateDir $sessionName
New-Item -ItemType Directory -Path $cookiePath -Force | Out-Null
Set-Location $privateDir
Write-Host 'FileKit | iCloud Photos sign-in only. No transfers here.'
Write-Host 'Enter the Apple Account shown in Settings on your iPhone. Password input is invisible.'
Write-Host 'Keep your password and verification codes in this window only.'
$userName = (Read-Host 'Apple Account email').Trim()
if ($userName -notmatch '^[^\s-][^\s]*@[^\s]+$') { throw 'Expected an Apple Account email.' }
$opts = @('--log-level','error','--password-provider','console','--username',$userName,'--cookie-directory',$cookiePath,'--auth-only')
if ((Read-Host 'Advanced Data Protection enabled? Press Enter if unsure, or y for web approval') -eq 'y') { $opts += '--adp-web-access' }
& $exe @opts
if ($LASTEXITCODE -ne 0) { throw 'Sign-in incomplete. No transfers started. Please do not share debug logs.' }
@{ email=$userName; adp=($opts -contains '--adp-web-access'); cookies=$sessionName } | ConvertTo-Json | Set-Content account.local.json -Encoding utf8
Write-Host 'Sign-in succeeded. You can close this window.'
