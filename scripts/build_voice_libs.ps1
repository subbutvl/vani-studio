<#
.SYNOPSIS
  Install the voice packages (Phase 2) into voice_libs\ beside the app.

.DESCRIPTION
  The voice helper runs on the app's own Python and PyTorch, with voice_libs\
  first on sys.path (see vani/voice/__init__.py). This fills that folder from
  packaging\voice-libs.txt, about 0.7 GB. Run it once after setting up .venv;
  build_exe.ps1 then copies the folder next to the exe.

  Run from the repo root with the venv's Python (it is found automatically):
      .\scripts\build_voice_libs.ps1
#>
[CmdletBinding()]
param(
    [string]$Target = (Join-Path (Split-Path $PSScriptRoot -Parent) 'voice_libs')
)
$ErrorActionPreference = 'Stop'
$Repo = Split-Path $PSScriptRoot -Parent
$Py = Join-Path $Repo '.venv\Scripts\python.exe'
if (-not (Test-Path $Py)) { throw "No .venv found at $Py. Set up the project first (docs/SETUP.md)." }

# Some of these install from GitHub. audiotools keeps test audio in Git LFS, and a
# broken or missing git-lfs makes the clone fail, so skip LFS files (not needed).
$env:GIT_CONFIG_COUNT = '3'
$env:GIT_CONFIG_KEY_0 = 'filter.lfs.process';  $env:GIT_CONFIG_VALUE_0 = ''
$env:GIT_CONFIG_KEY_1 = 'filter.lfs.smudge';   $env:GIT_CONFIG_VALUE_1 = 'cat'
$env:GIT_CONFIG_KEY_2 = 'filter.lfs.required'; $env:GIT_CONFIG_VALUE_2 = 'false'

$tmp = "$Target.partial"
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
Write-Host "==> Installing voice packages into $Target (about 0.7 GB, a few minutes)"
& $Py -m pip install --disable-pip-version-check --no-deps --target $tmp `
    -r (Join-Path $Repo 'packaging\voice-libs.txt') `
    --extra-index-url https://download.pytorch.org/whl/cu128
if ($LASTEXITCODE -ne 0) { throw "pip failed (exit $LASTEXITCODE). Run the script again: it starts over cleanly." }

if (Test-Path $Target) { Remove-Item $Target -Recurse -Force }
Move-Item $tmp $Target
$mb = [int]((Get-ChildItem $Target -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
Write-Host "==> Done: $Target ($mb MB)"
