<#
.SYNOPSIS
  Build dist\VaniStudio\ (VaniStudio.exe window + VaniStudioCLI.exe console) and check it.

.DESCRIPTION
  Run from the repo folder with the venv active:   .\scripts\build_exe.ps1
  - Builds with packaging\vani.spec into dist\VaniStudio\.
  - Writes dist\VaniStudio\config.json pointing models_dir at the repo's models\
    folder, so source and exe share one copy of the weights.
  - Copies bin\ffmpeg.exe / ffprobe.exe if present, creates the runtime folders.
  - Never copies any model files.
#>
[CmdletBinding()]
param(
    [switch]$SkipSelfTest,
    # Folder that receives VaniStudio\ (default: dist). Use another one to test a build
    # while the usual folder is open somewhere.
    [string]$OutDir = 'dist'
)
$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo

$Python = Join-Path $Repo '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) {
    throw "No venv found at .venv. Follow docs\SETUP.md first."
}

$DistRoot = Join-Path $Repo $OutDir
$Dist = Join-Path $DistRoot 'VaniStudio'
# PyInstaller replaces dist\VaniStudio. Keep what the built app made (clips, tracks,
# logs) in dist\_kept while it builds, and put it back afterwards. Nothing in
# dist\_kept is ever deleted: if a build fails, the files wait there for the next one.
$Keep = Join-Path $DistRoot '_kept'
$KeepNames = 'soundscapes', 'outputs', 'books', 'logs'
# Copy (never move) into the backup, then check the copy, before PyInstaller runs.
foreach ($n in $KeepNames) {
    $src = Join-Path $Dist $n
    if (-not (Test-Path $src)) { continue }
    $files = @(Get-ChildItem $src -Recurse -File -Force)
    if ($files.Count -eq 0) { continue }
    $dst = Join-Path $Keep $n
    New-Item -ItemType Directory -Force -Path $dst | Out-Null
    foreach ($f in $files) {
        $rel = $f.FullName.Substring($src.Length + 1)
        $target = Join-Path $dst $rel
        if (Test-Path $target) { continue }  # an older backup copy wins; never overwrite it
        New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
        Copy-Item -LiteralPath $f.FullName -Destination $target
        if ((Get-Item -LiteralPath $target).Length -ne $f.Length) { throw "Backup of $($f.FullName) failed; nothing was deleted." }
    }
    Write-Host "    backed up $($files.Count) file(s) in $n\ to $dst" -ForegroundColor DarkGray
}

Write-Host "==> Building VaniStudio with PyInstaller" -ForegroundColor Cyan
& $Python -m PyInstaller --noconfirm --clean --distpath $DistRoot --workpath build packaging\vani.spec
if ($LASTEXITCODE -ne 0) { throw ("PyInstaller failed (exit $LASTEXITCODE). Your earlier clips and tracks are safe in $Keep. " +
        "If the error says 'being used by another process', close any window, terminal or player " +
        "open inside $Dist and run the build again.") }

# Copy everything back, check every file arrived with its size, and only then drop the backup.
$restoredAll = $true
foreach ($n in $KeepNames) {
    $saved = Join-Path $Keep $n
    if (-not (Test-Path $saved)) { continue }
    $count = 0
    foreach ($f in Get-ChildItem $saved -Recurse -File -Force) {
        $rel = $f.FullName.Substring($saved.Length + 1)
        $target = Join-Path (Join-Path $Dist $n) $rel
        New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
        if (-not (Test-Path $target)) { Copy-Item -LiteralPath $f.FullName -Destination $target }
        if ((Get-Item -LiteralPath $target).Length -ne $f.Length) { $restoredAll = $false } else { $count++ }
    }
    Write-Host "    restored $count file(s) to $n\" -ForegroundColor DarkGray
}
if ((Test-Path $Keep) -and $restoredAll) {
    Remove-Item $Keep -Recurse -Force
} elseif (Test-Path $Keep) {
    Write-Warning "Some files could not be put back. A full copy stays in $Keep."
}

Write-Host "==> Writing config.json (models_dir -> repo models folder)" -ForegroundColor Cyan
$ModelsDir = Join-Path $Repo 'models'
# Carry over offline mode once the models are downloaded, so the exe never touches the network.
$Offline = $false
$RepoConfig = Join-Path $Repo 'config.json'
if (Test-Path $RepoConfig) { $Offline = [bool]((Get-Content $RepoConfig -Raw | ConvertFrom-Json).offline) }
$Config = @{ models_dir = $ModelsDir; offline = $Offline } | ConvertTo-Json
[System.IO.File]::WriteAllText((Join-Path $Dist 'config.json'), $Config, (New-Object System.Text.UTF8Encoding $false))

Write-Host "==> Creating runtime folders" -ForegroundColor Cyan
foreach ($d in 'bin', 'soundscapes', 'outputs', 'books', 'temp', 'logs') {
    New-Item -ItemType Directory -Force -Path (Join-Path $Dist $d) | Out-Null
}
foreach ($f in 'ffmpeg.exe', 'ffprobe.exe') {
    $src = Join-Path $Repo "bin\$f"
    if (Test-Path $src) { Copy-Item $src (Join-Path $Dist 'bin') -Force }
}

Write-Host "==> Copying fonts (only the files the app loads)" -ForegroundColor Cyan
$Fonts = & $Python -c "from vani.ui.theme import FONT_FILES; print(chr(10).join(FONT_FILES))"
foreach ($rel in $Fonts) {
    $src = Join-Path $Repo "assets/fonts/$rel"
    if (-not (Test-Path $src)) { Write-Warning "Font missing: $rel"; continue }
    $dst = Join-Path $Dist "assets/fonts/$rel"
    New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
    Copy-Item $src $dst -Force
    $lic = Join-Path (Split-Path (Split-Path $src)) 'OFL.txt'
    if (Test-Path $lic) { Copy-Item $lic (Split-Path (Split-Path $dst)) -Force }
}

Write-Host "==> Copying the voice packages (voice_libs, Phase 2)" -ForegroundColor Cyan
$VoiceLibs = Join-Path $Repo 'voice_libs'
if (Test-Path $VoiceLibs) {
    # robocopy: fast for many small files. Exit codes below 8 mean success.
    robocopy $VoiceLibs (Join-Path $Dist 'voice_libs') /MIR /NFL /NDL /NJH /NJS /NP /XD __pycache__ | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Copying voice_libs failed (robocopy exit $LASTEXITCODE)." }
    $global:LASTEXITCODE = 0
} else {
    Write-Warning "voice_libs not found: the Mantras voices will not work in this build. Run .\scripts\build_voice_libs.ps1 first."
}

Write-Host "==> Copying the app icon" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path (Join-Path $Dist 'assets/icons') | Out-Null
Copy-Item (Join-Path $Repo 'assets/icons/vani.png') (Join-Path $Dist 'assets/icons') -Force

$SizeMB = [math]::Round(((Get-ChildItem $Dist -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "==> Built $Dist ($SizeMB MB)" -ForegroundColor Green

if (-not $SkipSelfTest) {
    Write-Host "==> Running VaniStudioCLI.exe --selftest" -ForegroundColor Cyan
    & (Join-Path $Dist 'VaniStudioCLI.exe') --selftest
    if ($LASTEXITCODE -ne 0) { throw "Self-test failed (exit $LASTEXITCODE)" }
    Write-Host "==> Window start-up check (opens for 3 s)" -ForegroundColor Cyan
    & (Join-Path $Dist 'VaniStudioCLI.exe') --smoke
    if ($LASTEXITCODE -ne 0) { throw "Window start-up check failed (exit $LASTEXITCODE)" }
}
