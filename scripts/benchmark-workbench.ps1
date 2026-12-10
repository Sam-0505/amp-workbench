param([int[]]$Users = @(1,5,10), [int]$Seconds = 20, [int]$Jobs = 10)
$ErrorActionPreference = 'Stop'
$benchRoot = Split-Path -Parent $PSScriptRoot
$benchLinuxRoot = (wsl -d Ubuntu -- wslpath -a $benchRoot.Replace('\', '/')).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Could not resolve the project in WSL.' }
wsl -d Ubuntu -- bash "$benchLinuxRoot/scripts/benchmark-workbench.sh" --users @Users --seconds $Seconds --jobs $Jobs
exit $LASTEXITCODE
