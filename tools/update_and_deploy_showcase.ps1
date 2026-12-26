<#
.SYNOPSIS
    Rebuild the Fictional-Bands showcase data and deploy docs/ to Firebase Hosting.

.DESCRIPTION
    Invoked by scheduled /suno runs after a SUCCESS song generation.
    1. Verifies docs/firebase.json and docs/.firebaserc target the expected
       Firebase Hosting site/project (guards against deploying to the wrong site).
    2. Runs tools/build_showcase.py to regenerate docs/data/catalog.js and
       docs/data/playable.js.
    3. Verifies both generated files exist and are non-empty.
    4. Deploys docs/ to Firebase Hosting (unless -SkipDeploy is given).

    Compatible with Windows PowerShell 5.1. Exit code 0 = success, non-zero = failure.

.PARAMETER LedgerPath
    Genre-Fusion-Lab automation ledger (JSONL) passed to build_showcase.py.

.PARAMETER ExpectedSite
    Firebase Hosting site that firebase.json must target.

.PARAMETER ExpectedProject
    Firebase project that .firebaserc must default to.

.PARAMETER SkipDeploy
    Rebuild and verify only; do not contact Firebase.
#>
[CmdletBinding()]
param(
    [string]$LedgerPath = 'D:\Applications\Genre-Fusion-Lab\output\automation-ledger.jsonl',
    [string]$ExpectedSite = 'fictional-bands-suno',
    [string]$ExpectedProject = 'gen-lang-client-0740635133',
    [switch]$SkipDeploy
)

$ErrorActionPreference = 'Stop'

function Stop-Showcase {
    param([string]$Message)
    [Console]::Error.WriteLine("SHOWCASE_ERROR: $Message")
    exit 1
}

function Read-JsonFile {
    param([string]$Path)
    try {
        $raw = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
        return ($raw | ConvertFrom-Json)
    }
    catch {
        Stop-Showcase "Failed to parse JSON '$Path': $($_.Exception.Message)"
    }
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
$DocsDir = Join-Path $RepoRoot 'docs'

# --- Step 1: Firebase config guard -------------------------------------------
$FirebaseJson = Join-Path $DocsDir 'firebase.json'
$FirebaseRc = Join-Path $DocsDir '.firebaserc'

if (-not (Test-Path -LiteralPath $FirebaseJson -PathType Leaf)) {
    Stop-Showcase "Missing $FirebaseJson"
}
if (-not (Test-Path -LiteralPath $FirebaseRc -PathType Leaf)) {
    Stop-Showcase "Missing $FirebaseRc"
}

$fbConfig = Read-JsonFile $FirebaseJson
$rcConfig = Read-JsonFile $FirebaseRc

$hosting = $null
if ($null -ne $fbConfig) { $hosting = $fbConfig.hosting }
if ($null -eq $hosting) {
    Stop-Showcase "firebase.json has no 'hosting' section (or it is an array); refusing to continue."
}
if ($hosting.site -ne $ExpectedSite) {
    Stop-Showcase "firebase.json hosting.site is '$($hosting.site)', expected '$ExpectedSite'."
}
if ($hosting.public -ne '.') {
    Stop-Showcase "firebase.json hosting.public is '$($hosting.public)', expected '.'."
}

$defaultProject = $null
if ($null -ne $rcConfig -and $null -ne $rcConfig.projects) { $defaultProject = $rcConfig.projects.default }
if ($defaultProject -ne $ExpectedProject) {
    Stop-Showcase ".firebaserc projects.default is '$defaultProject', expected '$ExpectedProject'."
}
Write-Host "Firebase config OK (site=$ExpectedSite project=$ExpectedProject)"

# --- Step 2: Rebuild showcase data -------------------------------------------
$BuildScript = Join-Path $RepoRoot 'tools\build_showcase.py'
if (-not (Test-Path -LiteralPath $BuildScript -PathType Leaf)) {
    Stop-Showcase "Missing $BuildScript"
}

Write-Host "Rebuilding showcase data (ledger: $LedgerPath)"
& python $BuildScript --repo $RepoRoot --ledger $LedgerPath
if ($LASTEXITCODE -ne 0) {
    Stop-Showcase "build_showcase.py failed with exit code $LASTEXITCODE."
}

# --- Step 3: Verify generated files ------------------------------------------
foreach ($name in @('catalog.js', 'playable.js')) {
    $file = Join-Path (Join-Path $DocsDir 'data') $name
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        Stop-Showcase "Expected output missing: $file"
    }
    $size = (Get-Item -LiteralPath $file).Length
    if ($size -le 100) {
        Stop-Showcase "Expected output too small ($size bytes): $file"
    }
}

# --- Step 4: Optional dry run ------------------------------------------------
if ($SkipDeploy) {
    Write-Host 'SHOWCASE_REBUILD=OK DEPLOY=SKIPPED'
    exit 0
}

# --- Step 5: Deploy to Firebase Hosting --------------------------------------
Push-Location $DocsDir
try {
    & npx -y firebase-tools@latest deploy --only hosting --project $ExpectedProject --non-interactive
    if ($LASTEXITCODE -ne 0) {
        Stop-Showcase "firebase deploy failed with exit code $LASTEXITCODE."
    }
}
finally {
    Pop-Location
}

Write-Host "SHOWCASE_DEPLOY=OK SITE=$ExpectedSite URL=https://$ExpectedSite.web.app"
exit 0
