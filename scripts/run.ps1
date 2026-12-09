param([Parameter(ValueFromRemainingArguments=$true)][string[]]$AmpArguments)
$ErrorActionPreference = 'Stop'
$ampRepoRoot = Split-Path -Parent $PSScriptRoot
$ampWindowsPath = $ampRepoRoot.Replace('\', '/')
$ampResolvedPath = wsl -d Ubuntu -- wslpath -a $ampWindowsPath
if ($LASTEXITCODE -ne 0 -or -not $ampResolvedPath) { throw 'Could not resolve the project in WSL.' }
$ampLinuxRoot = $ampResolvedPath.Trim()
wsl -d Ubuntu -- bash "$ampLinuxRoot/scripts/run.sh" @AmpArguments
exit $LASTEXITCODE
