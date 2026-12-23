$ErrorActionPreference = "Stop"

$RepoUrl = "https://github.com/ershubhamkrsahu/codex-switch.git"
$RawBase = "https://raw.githubusercontent.com/ershubhamkrsahu/codex-switch/main"
$InstallDir = Join-Path $env:LOCALAPPDATA "codex-switch"
$BinDir = Join-Path $InstallDir "bin"

$ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { "" }
$LocalScript = if ($ScriptDir) { Join-Path $ScriptDir "codex_switch.py" } else { "" }

New-Item -ItemType Directory -Force -Path $InstallDir, $BinDir | Out-Null

if ($LocalScript -and (Test-Path $LocalScript)) {
    Copy-Item -Force $LocalScript (Join-Path $InstallDir "codex_switch.py")
    $LocalIntegration = Join-Path $ScriptDir "codex-integration"
    if (Test-Path $LocalIntegration) {
        New-Item -ItemType Directory -Force -Path (Join-Path $InstallDir "codex-integration") | Out-Null
        Copy-Item -Force (Join-Path $LocalIntegration "*") (Join-Path $InstallDir "codex-integration")
    }
} elseif (Get-Command git -ErrorAction SilentlyContinue) {
    if (Test-Path (Join-Path $InstallDir ".git")) {
        Write-Host "Updating $InstallDir..."
        git -C $InstallDir pull --ff-only origin main | Out-Null
    } else {
        Write-Host "Cloning codex-switch into $InstallDir..."
        $TmpClone = Join-Path $env:TEMP ("codex-switch-" + [guid]::NewGuid().ToString("N"))
        git clone --depth 1 $RepoUrl $TmpClone
        Copy-Item -Force -Recurse (Join-Path $TmpClone "*") $InstallDir
        Remove-Item -Recurse -Force $TmpClone
    }
} else {
    Write-Host "Downloading codex-switch into $InstallDir..."
    New-Item -ItemType Directory -Force -Path (Join-Path $InstallDir "codex-integration") | Out-Null
    Invoke-WebRequest -UseBasicParsing "$RawBase/codex_switch.py" -OutFile (Join-Path $InstallDir "codex_switch.py")
    Invoke-WebRequest -UseBasicParsing "$RawBase/codex-integration/SKILL.md" -OutFile (Join-Path $InstallDir "codex-integration\SKILL.md")
    Invoke-WebRequest -UseBasicParsing "$RawBase/codex-integration/switch.md" -OutFile (Join-Path $InstallDir "codex-integration\switch.md")
}

# Resolve Python command
$PyCmd = $null
if (Get-Command python -ErrorAction SilentlyContinue) {
    $PyCmd = "python"
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $PyCmd = "py -3"
} else {
    Write-Error "Python 3.10+ is required. Install from https://www.python.org/ or run: winget install Python.Python.3.12"
    exit 1
}

$MainPy = Join-Path $InstallDir "codex_switch.py"

@"
@echo off
$PyCmd "$MainPy" %*
"@ | Set-Content -Encoding ASCII (Join-Path $BinDir "codex-switch.cmd")

@"
@echo off
$PyCmd "$MainPy" %*
"@ | Set-Content -Encoding ASCII (Join-Path $BinDir "cs.cmd")

@"
@echo off
setlocal
set CODEX_SWITCH_AS_CODEX=1
$PyCmd "$MainPy" %*
"@ | Set-Content -Encoding ASCII (Join-Path $BinDir "codex.cmd")

# Install Codex skill & prompt
$CodexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE ".codex" }
$SkillDir = Join-Path $CodexHome "skills\switch"
$PromptDir = Join-Path $CodexHome "prompts"
New-Item -ItemType Directory -Force -Path $SkillDir, $PromptDir | Out-Null
if (Test-Path (Join-Path $InstallDir "codex-integration\SKILL.md")) {
    Copy-Item -Force (Join-Path $InstallDir "codex-integration\SKILL.md") (Join-Path $SkillDir "SKILL.md")
}
if (Test-Path (Join-Path $InstallDir "codex-integration\switch.md")) {
    Copy-Item -Force (Join-Path $InstallDir "codex-integration\switch.md") (Join-Path $PromptDir "switch.md")
}

# Prepend BinDir to User PATH so cs, codex-switch, and codex wrapper resolve first
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
$Parts = @()
if ($UserPath) {
    $Parts = $UserPath -split ";" | Where-Object { $_ -and ($_.TrimEnd("\") -ne $BinDir.TrimEnd("\")) }
}
$NewUserPath = (@($BinDir) + $Parts) -join ";"
[Environment]::SetEnvironmentVariable("Path", $NewUserPath, "User")

if (($env:Path -split ";") -notcontains $BinDir) {
    $env:Path = "$BinDir;$env:Path"
}

Write-Host ""
Write-Host "Installed codex-switch to $InstallDir" -ForegroundColor Cyan
Write-Host "  $BinDir\cs.cmd"
Write-Host "  $BinDir\codex-switch.cmd"
Write-Host "  $BinDir\codex.cmd (pins active cs account)"

if (-not (Get-Command fzf -ErrorAction SilentlyContinue)) {
    Write-Host ""
    Write-Host "Tip: Install fzf for the interactive picker window (optional; numbered selector works without it):" -ForegroundColor Yellow
    Write-Host "  winget install junegunn.fzf"
}

Write-Host ""
Write-Host "Done! Open a new terminal (or run directly here):" -ForegroundColor Green
Write-Host "  cs      # pick or add an account"
Write-Host "  codex   # launch Codex with the active cs account"
