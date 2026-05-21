param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$PytestArgs
)

$workspace = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $workspace ".venv\Scripts\python.exe"
$pyVenvConfig = Join-Path $workspace ".venv\pyvenv.cfg"

if (Test-Path $venvPython) {
    $python = $venvPython
} elseif (Test-Path $pyVenvConfig) {
    $python = (
        Select-String -Path $pyVenvConfig -Pattern "^executable\s*=\s*(.+)$"
    ).Matches[0].Groups[1].Value.Trim()
} else {
    throw "No project Python interpreter was found."
}

if (-not $PytestArgs -or $PytestArgs.Count -eq 0) {
    $PytestArgs = @("tests")
}

& $python -m pytest @PytestArgs
