<#
.SYNOPSIS
  One-command, idempotent Windows 10/11 bootstrap matching this my-rig repo.
  Single source of truth: reads Brave policies, Web Store extensions, local GitHub
  extensions, and sanitized UI defaults directly from the shared my-rig configs.

.USAGE
  # Standard full setup (run in elevated PowerShell 7 or Windows PowerShell):
  powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1

  # Minimal setup (skips heavy apps like Android Studio, LibreOffice, OBS):
  powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -Minimal

  # Skip winget installs (configs, policies, cleaner, privacy, shell only):
  powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -SkipApps

  # Also apply Windows privacy/telemetry permission hardening:
  powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -HardenPrivacy
#>

[CmdletBinding()]
param(
    [switch]$Minimal,
    [switch]$SkipApps,
    [switch]$HardenPrivacy
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)

Write-Host "==> my-rig Windows Bootstrap (Repo: $RepoRoot, Admin: $IsAdmin)" -ForegroundColor Cyan

# ---------------------------------------------------------------------------
# 1. Curated App Install via winget (mirrors Linux install-apps.sh)
# ---------------------------------------------------------------------------
if (-not $SkipApps) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Warning "winget not found. Install 'App Installer' from Microsoft Store and re-run."
    } else {
        $CorePkgs = @(
            "Microsoft.WindowsTerminal",
            "Microsoft.PowerShell",
            "Git.Git",
            "GitHub.cli",
            "junegunn.fzf",
            "BurntSushi.ripgrep.MSVC",
            "ajeetdsouza.zoxide",
            "sharkdp.bat",
            "eza-community.eza",
            "astral-sh.uv",
            "OpenJS.NodeJS.LTS",
            "GoLang.Go",
            "Rustlang.Rustup",
            "EclipseAdoptium.Temurin.21.JDK",
            "Google.PlatformTools",
            "Genymobile.scrcpy"
        )
        $DailyPkgs = @(
            "Brave.Brave",
            "Zen-Team.Zen-Browser",
            "Obsidian.Obsidian",
            "KeePassXCTeam.KeePassXC",
            "Anki.Anki",
            "VideoLAN.VLC",
            "yt-dlp.yt-dlp",
            "qBittorrent.qBittorrent",
            "LocalSend.LocalSend",
            "KDE.KDEConnect",
            "Proton.ProtonVPN",
            "Microsoft.VisualStudioCode"
        )
        $HeavyPkgs = @(
            "Google.AndroidStudio",
            "TheDocumentFoundation.LibreOffice",
            "OBSProject.OBSStudio"
        )

        $ToInstall = @($CorePkgs + $DailyPkgs)
        if (-not $Minimal) { $ToInstall += $HeavyPkgs }

        Write-Host "==> 1. Installing/upgrading $($ToInstall.Count) curated apps via winget..." -ForegroundColor Cyan
        foreach ($id in $ToInstall) {
            Write-Host "  -> $id"
            winget install --id $id --exact --silent --accept-package-agreements --accept-source-agreements --disable-interactivity 2>$null | Out-Null
        }
    }
}

# ---------------------------------------------------------------------------
# 2. Brave Debloat, Energy Saver & Web Store Extensions (HKLM Registry Policy)
#    Reads the EXACT same JSON files used by Linux!
# ---------------------------------------------------------------------------
Write-Host "==> 2. Applying Brave debloat, energy saver & extension policies..." -ForegroundColor Cyan
$DebloatJson = Join-Path $RepoRoot "system\etc\brave\policies\managed\debloat-performance.json"
$ExtJson     = Join-Path $RepoRoot "system\etc\brave\policies\managed\extensions.json"

if ($IsAdmin) {
    $BraveReg = "HKLM:\SOFTWARE\Policies\BraveSoftware\Brave"
    New-Item -Path $BraveReg -Force | Out-Null

    if (Test-Path $DebloatJson) {
        $pol = Get-Content $DebloatJson -Raw | ConvertFrom-Json
        foreach ($prop in $pol.PSObject.Properties) {
            $val = $prop.Value
            if ($val -is [bool]) { $val = [int]$val }
            New-ItemProperty -Path $BraveReg -Name $prop.Name -Value $val -PropertyType DWord -Force | Out-Null
        }
        Write-Host "  Applied debloat & energy-saver policies to $BraveReg"
    }

    if (Test-Path $ExtJson) {
        $extPol = Get-Content $ExtJson -Raw | ConvertFrom-Json
        $extSettingsCompact = ($extPol.ExtensionSettings | ConvertTo-Json -Depth 6 -Compress)
        New-ItemProperty -Path $BraveReg -Name "ExtensionSettings" -Value $extSettingsCompact -PropertyType String -Force | Out-Null
        Write-Host "  Applied curated Web Store ExtensionSettings policy"
    }
} else {
    Write-Warning "Not running as Administrator — skipped HKLM Brave policies & power/scheduled task admin steps. Re-run elevated to apply."
}

# ---------------------------------------------------------------------------
# 3. Sync Personal GitHub Brave Extensions & Apply Sanitized Brave UI Defaults
# ---------------------------------------------------------------------------
Write-Host "==> 3. Syncing personal GitHub Brave extensions & sanitized UI defaults..." -ForegroundColor Cyan
$LocalExtCfg = Join-Path $RepoRoot ".config\brave-local-extensions.json"
$LocalExtDir = Join-Path $env:LOCALAPPDATA "brave-extensions"
$LoadedPaths = @()

if ((Test-Path $LocalExtCfg) -and (Get-Command git -ErrorAction SilentlyContinue)) {
    New-Item -ItemType Directory -Path $LocalExtDir -Force | Out-Null
    $cfg = Get-Content $LocalExtCfg -Raw | ConvertFrom-Json
    foreach ($entry in $cfg.extensions) {
        $target = Join-Path $LocalExtDir $entry.name
        if (Test-Path (Join-Path $target ".git")) {
            git -C $target pull --ff-only 2>$null | Out-Null
        } else {
            git clone --depth 1 $entry.repo $target 2>$null | Out-Null
        }
        $extPath = if ($entry.subdir) { Join-Path $target $entry.subdir } else { $target }
        $mfPath = Join-Path $extPath "manifest.json"
        if (Test-Path $mfPath) {
            try {
                $mdata = Get-Content $mfPath -Raw | ConvertFrom-Json
                if (($mdata.manifest_version -in 2, 3) -and $mdata.version) {
                    $LoadedPaths += $extPath
                }
            } catch {}
        }
    }

    # Create a convenient Desktop shortcut launching Brave with local GitHub extensions
    if ($LoadedPaths.Count -gt 0) {
        $BraveExe = @(
            "$env:ProgramFiles\BraveSoftware\Brave-Browser\Application\brave.exe",
            "$env:LOCALAPPDATA\BraveSoftware\Brave-Browser\Application\brave.exe"
        ) | Where-Object { Test-Path $_ } | Select-Object -First 1

        if ($BraveExe) {
            $Wsh = New-Object -ComObject WScript.Shell
            $Lnk = $Wsh.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "Brave (Local Ext).lnk"))
            $Lnk.TargetPath = $BraveExe
            $Lnk.Arguments = "--load-extension=`"$($LoadedPaths -join ',')`""
            $Lnk.Save()
            Write-Host "  Synced $($LoadedPaths.Count) GitHub extensions & created 'Brave (Local Ext).lnk'"
        }
    }
}

# Apply sanitized Brave UI & Shields Adblock defaults safely (only when Brave is closed)
$DefaultsJson = Join-Path $RepoRoot ".config\brave-profile-defaults.json"
if ((Test-Path $DefaultsJson) -and -not (Get-Process brave -ErrorAction SilentlyContinue)) {
    $BraveUserDir = Join-Path $env:LOCALAPPDATA "BraveSoftware\Brave-Browser\User Data"
    $PrefFile = Join-Path $BraveUserDir "Default\Preferences"
    $LocalStateFile = Join-Path $BraveUserDir "Local State"
    $defaults = Get-Content $DefaultsJson -Raw | ConvertFrom-Json

    function Merge-JsonObj($dst, $src) {
        foreach ($p in $src.PSObject.Properties) {
            if ($p.Value -is [PSCustomObject] -and $dst.PSObject.Properties[$p.Name] -and $dst.($p.Name) -is [PSCustomObject]) {
                Merge-JsonObj $dst.($p.Name) $p.Value
            } else {
                $dst | Add-Member -NotePropertyName $p.Name -NotePropertyValue $p.Value -Force
            }
        }
    }

    New-Item -ItemType Directory -Path (Split-Path $PrefFile) -Force | Out-Null
    $prefsObj = if (Test-Path $PrefFile) { Copy-Item $PrefFile "$PrefFile.bak" -Force; Get-Content $PrefFile -Raw | ConvertFrom-Json } else { [PSCustomObject]@{} }
    Merge-JsonObj $prefsObj $defaults.preferences
    $prefsObj | ConvertTo-Json -Depth 20 -Compress | Set-Content -Path $PrefFile -Encoding UTF8

    $lsObj = if (Test-Path $LocalStateFile) { Copy-Item $LocalStateFile "$LocalStateFile.bak" -Force; Get-Content $LocalStateFile -Raw | ConvertFrom-Json } else { [PSCustomObject]@{} }
    Merge-JsonObj $lsObj $defaults.local_state
    $lsObj | ConvertTo-Json -Depth 20 -Compress | Set-Content -Path $LocalStateFile -Encoding UTF8
    Write-Host "  Applied sanitized Brave UI, Energy Saver & Shields adblock defaults"
} else {
    Write-Host "  Brave is running (or defaults missing) — skipped live Preferences patch to prevent corruption."
}

# ---------------------------------------------------------------------------
# 4. Runtime Sharing Policy (Single JDK + System Python via uv)
# ---------------------------------------------------------------------------
Write-Host "==> 4. Configuring single-copy Gradle JDK & uv Python policies..." -ForegroundColor Cyan
$GradleDir = Join-Path $env:USERPROFILE ".gradle"
New-Item -ItemType Directory -Path $GradleDir -Force | Out-Null
Copy-Item (Join-Path $RepoRoot ".gradle\gradle.properties") (Join-Path $GradleDir "gradle.properties") -Force
[Environment]::SetEnvironmentVariable("UV_PYTHON_PREFERENCE", "system", "User")

# ---------------------------------------------------------------------------
# 5. Battery CPU Turbo Policy (OFF on Battery, ON on AC — mirrors cosmic-auto-turbo)
# ---------------------------------------------------------------------------
Write-Host "==> 5. Tuning Windows Power Plan (CPU Turbo OFF on battery, ON on AC)..." -ForegroundColor Cyan
try {
    # Subgroup Processor (54533251...), Setting PERFBOOSTMODE (be337238...)
    # 0 = Disabled on Battery (DC), 2 = Aggressive on AC
    powercfg /setdcvalueindex SCHEME_CURRENT 54533251-82be-4824-96c1-47b60b740d00 be337238-0d82-4146-a960-4f3749d470c7 0 | Out-Null
    powercfg /setacvalueindex SCHEME_CURRENT 54533251-82be-4824-96c1-47b60b740d00 be337238-0d82-4146-a960-4f3749d470c7 2 | Out-Null
    powercfg /setactive SCHEME_CURRENT | Out-Null
    Write-Host "  Power Plan updated: CPU Turbo disabled on battery, enabled on AC."
} catch {
    Write-Warning "Could not update powercfg boost mode: $_"
}

# ---------------------------------------------------------------------------
# 6. Install PowerShell Profile (Live PSReadLine Dropdown + Aliases)
# ---------------------------------------------------------------------------
Write-Host "==> 6. Installing PowerShell profile (live history dropdown + helpers)..." -ForegroundColor Cyan
$ScriptsDir = Join-Path $env:LOCALAPPDATA "dotfiles-scripts"
New-Item -ItemType Directory -Path $ScriptsDir -Force | Out-Null
Copy-Item (Join-Path $PSScriptRoot "clean-system.ps1")        $ScriptsDir -Force
Copy-Item (Join-Path $PSScriptRoot "runtime-audit.ps1")       $ScriptsDir -Force
Copy-Item (Join-Path $PSScriptRoot "privacy-permissions.ps1") $ScriptsDir -Force

foreach ($profPath in @(
    (Join-Path ([Environment]::GetFolderPath("MyDocuments")) "PowerShell\Microsoft.PowerShell_profile.ps1"),
    (Join-Path ([Environment]::GetFolderPath("MyDocuments")) "WindowsPowerShell\Microsoft.PowerShell_profile.ps1")
)) {
    New-Item -ItemType Directory -Path (Split-Path $profPath) -Force | Out-Null
    Copy-Item (Join-Path $PSScriptRoot "profile.ps1") $profPath -Force
}

# ---------------------------------------------------------------------------
# 7. Register Weekly Safe Auto-Cleaner Scheduled Task (AC-only)
# ---------------------------------------------------------------------------
Write-Host "==> 7. Registering weekly AC-only safe cache cleaner task..." -ForegroundColor Cyan
try {
    $CleanScript = Join-Path $ScriptsDir "clean-system.ps1"
    $Action   = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$CleanScript`""
    $Trigger  = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 2:00PM
    $Settings = New-ScheduledTaskSettingsSet -DisallowDemandStart:$false -StartWhenAvailable -DontStopIfGoingOnBatteries:$false -DisallowStartIfOnBatteries
    Register-ScheduledTask -TaskName "DotfilesWeeklyClean" -Action $Action -Trigger $Trigger -Settings $Settings -Description "Weekly safe cache cleaner from Dotfiles (AC-only, never touches user data)" -Force | Out-Null
    Write-Host "  Scheduled Task 'DotfilesWeeklyClean' registered (Sundays 14:00, AC-only)."
} catch {
    Write-Warning "Could not register scheduled task (try running elevated): $_"
}

# ---------------------------------------------------------------------------
# 8. Privacy & Permission Audit (and optional hardening)
# ---------------------------------------------------------------------------
Write-Host "==> 8. Running Windows privacy & permissions check..." -ForegroundColor Cyan
if ($HardenPrivacy) {
    & (Join-Path $PSScriptRoot "privacy-permissions.ps1") -Harden
} else {
    & (Join-Path $PSScriptRoot "privacy-permissions.ps1") -ReportOnly
}

# ---------------------------------------------------------------------------
# 9. Fetch aesthetic-wallpapers (static images only, skipping GIFs)
# ---------------------------------------------------------------------------
Write-Host "==> 9. Fetching aesthetic-wallpapers into Pictures\Wallpapers (excluding GIFs)..." -ForegroundColor Cyan
$WallTarget = Join-Path ([Environment]::GetFolderPath("MyPictures")) "Wallpapers\aesthetic-wallpapers"
if (-not (Test-Path $WallTarget) -and (Get-Command git -ErrorAction SilentlyContinue)) {
    New-Item -ItemType Directory -Path (Split-Path $WallTarget) -Force | Out-Null
    git clone --depth 1 --filter=blob:none --no-checkout https://github.com/D3Ext/aesthetic-wallpapers.git $WallTarget
    if ($LASTEXITCODE -eq 0) {
        git -C $WallTarget sparse-checkout set --no-cone '/images/*' '!*.gif' '!*.GIF'
        git -C $WallTarget checkout
        Get-ChildItem -Path $WallTarget -Recurse -Filter *.gif -File -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
    }
} else {
    Write-Host "  aesthetic-wallpapers already present (or git missing)."
}

Write-Host "`n==> Windows Bootstrap Complete!" -ForegroundColor Green
Write-Host "    Commands available in new terminals: clean-preview, clean-system, runtime-audit, privacy-audit" -ForegroundColor Gray
