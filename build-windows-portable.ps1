#Requires -Version 5.1
<#
.SYNOPSIS
  Builds Odysseus Windows portable EXE and installer.
.DESCRIPTION
  Produces:
    dist\Odysseus\Odysseus.exe   -- standalone portable app (onedir)
    dist\OdysseusSetup-{version}.exe -- Inno Setup installer
  Requirements: Python 3.11+, Inno Setup 6+ (optional)
#>

$ErrorActionPreference = "Stop"
$SCRIPT_DIR = $PSScriptRoot
Set-Location -Path $SCRIPT_DIR

$APP_VERSION = "1.0.4"
$APP_NAME = "Odysseus"
$APP_ICON = "static\icons\desktop_icon.ico"
$DIST_DIR = "dist"
$BUILD_DIR = "dist\Odysseus"
$TEMP_BUILD_DIR = "dist\OdysseusTemp"

function Write-Step($msg) {
    Write-Host ""
    Write-Host ("==> " + $msg) -ForegroundColor Cyan
}
function Fail($msg) {
    Write-Host ""
    Write-Host ("ERROR: " + $msg) -ForegroundColor Red
    exit 1
}

# 1. Find Python
Write-Step "Finding Python"
$pyExe = $null
if (Test-Path ".venv\Scripts\python.exe") {
    $pyExe = (Resolve-Path ".venv\Scripts\python.exe").Path
} else {
    foreach ($c in @("py", "python")) {
        $cmd = Get-Command $c -ErrorAction SilentlyContinue
        if ($cmd) { $pyExe = $cmd.Source; break }
    }
    if ($pyExe -and ($pyExe -like "*WindowsApps*python.exe")) {
        $pyCmd = Get-Command py -ErrorAction SilentlyContinue
        if ($pyCmd) { $pyExe = $pyCmd.Source }
    }
}
if (-not $pyExe) { Fail "Python not found" }
Write-Host ("Using: " + $pyExe)

# 2. Install dependencies
Write-Step "Installing build dependencies"
& $pyExe -m pip install --upgrade pip --quiet
& $pyExe -m pip install -r requirements.txt pyinstaller packaging 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { Fail "pip install failed." }

# 3. Clean previous builds
Write-Step "Cleaning previous build artifacts"
foreach ($dir in @($BUILD_DIR, $TEMP_BUILD_DIR, "build")) {
    Remove-Item -Recurse -Force $dir -ErrorAction SilentlyContinue
    Write-Host ("  removed: " + $dir)
}

# 4. Build portable EXE
Write-Step "Building portable EXE with PyInstaller"
$dataArgs = @(
    "--add-data", "static;static",
    "--add-data", "scripts;scripts",
    "--add-data", "mcp_servers;mcp_servers",
    "--add-data", "services/hwfit/data;services/hwfit/data",
    "--add-data", "config;config",
    "--add-data", ".env.example;.env.example"
)

# Heavy packages NOT needed by core app (lazy imports or transitive deps)
$excludeModules = @(
    "torch", "torchvision",
    "jax", "jaxlib",
    "cv2",
    "googleapiclient",
    "pyarrow",
    "pandas",
    "matplotlib",
    "grpc",
    "scipy"
)

& $pyExe -m PyInstaller --noconfirm --clean --onedir --noconsole `
    --distpath $TEMP_BUILD_DIR --upx-exclude "*" `
    --icon=$APP_ICON --name $APP_NAME @dataArgs @($excludeModules | ForEach-Object {"--exclude-module", $_}) launcher.py
if ($LASTEXITCODE -ne 0) { Fail "PyInstaller build failed." }

Write-Host "Moving to $BUILD_DIR"
Remove-Item -Recurse -Force $BUILD_DIR -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $BUILD_DIR -Force | Out-Null
Copy-Item "$TEMP_BUILD_DIR\$APP_NAME\Odysseus.exe" $BUILD_DIR\ -Force
Copy-Item "$TEMP_BUILD_DIR\$APP_NAME\_internal" $BUILD_DIR\ -Recurse -Force
if (-not (Test-Path "$BUILD_DIR\_internal")) { Fail "_internal directory missing after copy!" }
Remove-Item -Recurse -Force $TEMP_BUILD_DIR -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force "build" -ErrorAction SilentlyContinue

Write-Host ""
Write-Host "EXE built: $SCRIPT_DIR\$BUILD_DIR\$APP_NAME.exe" -ForegroundColor Green
$exeSize = (Get-Item "$BUILD_DIR\$APP_NAME.exe").Length / 1MB
Write-Host ("Size: {0:N1} MB" -f $exeSize) -ForegroundColor Gray
$internalSize = (Get-ChildItem "$BUILD_DIR\_internal" -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
Write-Host ("_internal payload: {0:N0} files, {1:N0} MB" -f @((Get-ChildItem "$BUILD_DIR\_internal" -Recurse -File | Measure-Object).Count, $internalSize)) -ForegroundColor Gray

# 5. Build installer (if Inno Setup available)
Write-Step "Building Windows installer"
$isccPaths = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
    "${env:LOCALAPPDATA}\Programs\Inno Setup 6\ISCC.exe",
    "${env:LOCALAPPDATA}\Programs\Inno Setup 5\ISCC.exe"
)
$iscc = $null
foreach ($p in $isccPaths) {
    if (Test-Path $p) { $iscc = $p; break }
}

if ($iscc) {
    Write-Host ("Using: " + $iscc)
    & $iscc "installer\setup.iss"
    if ($LASTEXITCODE -ne 0) { Fail "Inno Setup build failed." }
    $setupPath = "$DIST_DIR\OdysseusSetup-$APP_VERSION.exe"
    if (Test-Path $setupPath) {
        $setupSize = (Get-Item $setupPath).Length / 1MB
        Write-Host "Installer: $SCRIPT_DIR\$setupPath" -ForegroundColor Green
        Write-Host ("Size: {0:N1} MB" -f $setupSize) -ForegroundColor Gray
    }
} else {
    Write-Host "Inno Setup not found - installer skipped." -ForegroundColor Yellow
    Write-Host "Install from https://jrsoftware.org/isdl.php" -ForegroundColor Yellow
}

# Done
Write-Host ""
Write-Host "Build complete!" -ForegroundColor Green
Write-Host ("  Portable EXE:  $BUILD_DIR\$APP_NAME.exe") -ForegroundColor White
Write-Host ("  Installer:     $DIST_DIR\OdysseusSetup-$APP_VERSION.exe") -ForegroundColor White
