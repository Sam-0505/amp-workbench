param([ValidateSet('setup','start','stop','test')][string]$Command = 'start')
$ErrorActionPreference = 'Stop'
$wbRoot = Split-Path -Parent $PSScriptRoot
$wbLinuxRoot = (wsl -d Ubuntu -- wslpath -a $wbRoot.Replace('\', '/')).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Could not resolve the project in WSL.' }
if ($Command -eq 'setup') {
    Push-Location (Join-Path $wbRoot 'workbench/web')
    try {
        npm ci
        if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed.' }
        npm run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
    } finally { Pop-Location }
}
wsl -d Ubuntu -- bash "$wbLinuxRoot/scripts/workbench.sh" $Command
exit $LASTEXITCODE
