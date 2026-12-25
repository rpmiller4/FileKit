$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$a=Get-Content state/photos/account.local.json -Raw | ConvertFrom-Json
$cookiePath=Join-Path (Resolve-Path state/photos) $a.cookies
$exe = Join-Path $PSScriptRoot '.tools\icloudpd-1.36.2-windows-amd64.exe'
$opts=@('--log-level','error','--username',$a.email,'--cookie-directory',$cookiePath)
if ($a.adp) { $opts+='--adp-web-access' }
Write-Host "FileKit | Confirm iCloud Photos access. If prompted, enter your password here only."
Write-Host "The previous session could not be reused. This checks access without saving your password."
& $exe --password-provider console @opts --list-libraries
if ($LASTEXITCODE -ne 0) { 'access-failed' | Set-Content state/photos/access.txt; throw 'Photo library access failed.' }
Write-Host 'Photos access worked. Checking if the session can be reused.'
& $exe --password-provider parameter @opts --auth-only
if ($LASTEXITCODE -ne 0) { 'reuse-failed' | Set-Content state/photos/access.txt; throw 'Session could not be reused.' }
'ready' | Set-Content state/photos/access.txt
Write-Host 'Ready. You may close this window.'
