<#
.SYNOPSIS
  Windows PowerShell wrapper for the snowlab CLI (project-local .venv only).
.DESCRIPTION
  lab.ps1 setup            create .venv and install pinned dependencies (no global installs)
  lab.ps1 check            ruff format --check, ruff check, pytest (local only; zero live calls)
  lab.ps1 demo             fixtures validate, 18 local eval cases, MCP smoke, report
  lab.ps1 <snowlab args>   pass through, e.g.  lab.ps1 ask --mode local_reference --case EV-01
  The exit code of the last snowlab/pytest command is returned unchanged.
#>
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $Root '.venv\Scripts\python.exe'

function Invoke-Checked([string]$Exe, [string[]]$ArgList) {
    & $Exe @ArgList
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Push-Location $Root
try {
    $cmd = if ($Rest.Count -gt 0) { $Rest[0] } else { 'help' }
    switch ($cmd) {
        'setup' {
            if (-not (Test-Path $Py)) { Invoke-Checked 'python' @('-m', 'venv', '.venv') }
            Invoke-Checked $Py @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', 'requirements.lock')
            Invoke-Checked $Py @('-m', 'pip', 'install', '--disable-pip-version-check', '--no-deps', '-e', '.')
        }
        'check' {
            Invoke-Checked $Py @('-m', 'ruff', 'format', '--check', 'src', 'tests', 'scripts')
            Invoke-Checked $Py @('-m', 'ruff', 'check', 'src', 'tests', 'scripts')
            Invoke-Checked $Py @('-m', 'pytest', '-q')
        }
        'demo' {
            Invoke-Checked $Py @('-m', 'snowlab', 'fixtures', 'validate')
            Invoke-Checked $Py @('-m', 'snowlab', 'evaluate', '--mode', 'local_reference')
            Invoke-Checked $Py @('-m', 'snowlab', 'mcp-smoke')
            Invoke-Checked $Py @('-m', 'snowlab', 'report')
        }
        'help' { Get-Help $PSCommandPath -Detailed; exit 0 }
        default {
            & $Py -m snowlab @Rest
            exit $LASTEXITCODE
        }
    }
}
finally { Pop-Location }
