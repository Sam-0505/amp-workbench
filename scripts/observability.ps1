param([ValidateSet('setup','start','stop','status')][string]$Command = 'start')
$ErrorActionPreference = 'Stop'
$obsRoot = Split-Path -Parent $PSScriptRoot
$obsLinuxRoot = (wsl -d Ubuntu -- wslpath -a $obsRoot.Replace('\', '/')).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Could not resolve the project in WSL.' }
wsl -d Ubuntu -- bash "$obsLinuxRoot/scripts/observability.sh" $Command
exit $LASTEXITCODE
