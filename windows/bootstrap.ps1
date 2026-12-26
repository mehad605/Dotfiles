<#
.SYNOPSIS
  Resumable, drift-aware, parallel Windows 10/11 bootstrap for my-rig.
  Features:
    - Pause / Resume safety: checkpoints every step atomically to
      %LOCALAPPDATA%\my-rig\bootstrap-state.json so Ctrl+C / reboot / shutdown
      resumes right where it left off without redoing finished steps.
    - Multi-run Drift Detection: after initial completion, re-running checks ONLY
      what changed (uninstalled apps, changed Brave policies, missing configs/tasks),
      asks for confirmation per category, and restores ONLY those items.
      If nothing changed, exits immediately with "Already up to date".
    - Fast winget tuning: automatically switches winget downloader to 'wininet'
      (fixes slow Windows Delivery Optimization throttling), refreshes sources once,
      and queries installed apps in 1 single pass (0ms skip for installed apps).
    - Safe parallelism: clones all 4 GitHub Brave extensions + blobless sparse
      aesthetic-wallpapers (excluding GIFs) concurrently via background jobs.

.USAGE
  powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1                  # Full run / resume / drift check
  powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -Minimal         # Skip Android Studio, LibreOffice, OBS
  powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -Check           # Read-only drift & status audit
  powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -Yes             # Auto-confirm drift repairs
  powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -HardenPrivacy   # Also apply reversible privacy hardening
  powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -ResetState      # Clear checkpoint and run fresh
#>

[CmdletBinding()]
param(
    [switch]$Minimal,
    [switch]$SkipApps,
    [switch]$Gaming,
    [switch]$NoGaming,
    [switch]$HardenPrivacy,
    [switch]$Check,
    [switch]$Yes,
    [switch]$NoTui,
    [switch]$Demo,
    [switch]$ResetState
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$StateDir = Join-Path $env:LOCALAPPDATA "my-rig"
$StateFile = Join-Path $StateDir "bootstrap-state.json"
$IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)

New-Item -ItemType Directory -Path $StateDir -Force | Out-Null
if ($ResetState -and (Test-Path $StateFile)) { Remove-Item $StateFile -Force }

# ---------------------------------------------------------------------------
# Atomic JSON Checkpoint Helpers
# ---------------------------------------------------------------------------
function Get-State {
    if (-not (Test-Path $StateFile)) { return [PSCustomObject]@{ completed = $false; steps = [PSCustomObject]@{} } }
    try {
        $d = Get-Content $StateFile -Raw | ConvertFrom-Json
        if (-not $d.steps) { $d | Add-Member -NotePropertyName "steps" -NotePropertyValue ([PSCustomObject]@{}) -Force }
        return $d
    } catch {
        return [PSCustomObject]@{ completed = $false; steps = [PSCustomObject]@{} }
    }
}

function Save-State($stateObj) {
    $tmp = "$StateFile.tmp"
    $stateObj | ConvertTo-Json -Depth 10 | Set-Content -Path $tmp -Encoding UTF8
    Move-Item -Path $tmp -Destination $StateFile -Force
}

function Test-StepDone([string]$Key) {
    $st = Get-State
    if ($Key -eq "__completed__") { return [bool]$st.completed }
    return ($st.steps.PSObject.Properties[$Key] -and $st.steps.$Key -eq "done")
}

function Set-StepDone([string]$Key) {
    $st = Get-State
    if ($Key -eq "__completed__") {
        $st | Add-Member -NotePropertyName "completed" -NotePropertyValue $true -Force
        $st | Add-Member -NotePropertyName "completed_at" -NotePropertyValue ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()) -Force
    } else {
        $st.steps | Add-Member -NotePropertyName $Key -NotePropertyValue "done" -Force
        $st | Add-Member -NotePropertyName "updated_at" -NotePropertyValue ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()) -Force
    }
    Save-State $st
}

function Confirm-Action([string]$Prompt) {
    if ($Yes) { return $true }
    $ans = Read-Host "$Prompt [y/N]"
    return ($ans -match '^[yY]([eE][sS])?$')
}

# ---------------------------------------------------------------------------
# Curated App List + Fast winget Tuning & Single-Pass Installed Check
# ---------------------------------------------------------------------------
$CorePkgs = @(
    "Microsoft.WindowsTerminal", "Microsoft.PowerShell", "Git.Git", "GitHub.cli",
    "junegunn.fzf", "BurntSushi.ripgrep.MSVC", "ajeetdsouza.zoxide", "sharkdp.bat",
    "eza-community.eza", "astral-sh.uv", "OpenJS.NodeJS.LTS", "GoLang.Go",
    "Rustlang.Rustup", "EclipseAdoptium.Temurin.21.JDK", "Google.PlatformTools", "Genymobile.scrcpy"
)
$DailyPkgs = @(
    "Brave.Brave", "Zen-Team.Zen-Browser", "Obsidian.Obsidian", "KeePassXCTeam.KeePassXC",
    "Anki.Anki", "VideoLAN.VLC", "yt-dlp.yt-dlp", "qBittorrent.qBittorrent",
    "LocalSend.LocalSend", "KDE.KDEConnect", "Proton.ProtonVPN", "Microsoft.VisualStudioCode"
)
$HeavyPkgs = @("Google.AndroidStudio", "TheDocumentFoundation.LibreOffice", "OBSProject.OBSStudio")
$GamingPkgs = @("Valve.Steam", "HeroicGamesLauncher.HeroicGamesLauncher", "mtkennerly.ludusavi")

# Resolve persisted/interactive optional Gamer Setup choice
$stInit = Get-State
$script:EnableGaming = $false
if ($Gaming) { $script:EnableGaming = $true }
elseif ($NoGaming) { $script:EnableGaming = $false }
elseif ($null -ne $stInit.PSObject.Properties["gaming"]) { $script:EnableGaming = [bool]$stInit.gaming }
elseif (-not $Check -and -not $Demo -and -not $Yes) {
    $gAns = Read-Host "Include optional Gamer Setup (Steam, Heroic Games Launcher, Ludusavi)? [y/N]"
    $script:EnableGaming = ($gAns -match '^[yY]([eE][sS])?$')
}
if (-not $Check -and -not $Demo) {
    $stInit | Add-Member -NotePropertyName "gaming" -NotePropertyValue $script:EnableGaming -Force
    Save-State $stInit
}

$DesiredApps = @($CorePkgs + $DailyPkgs)
if (-not $Minimal) { $DesiredApps += $HeavyPkgs }
if ($script:EnableGaming) { $DesiredApps += $GamingPkgs }

function Optimize-WingetSpeed {
    # Fix notoriously slow default Delivery Optimization ('do') downloader by switching winget to 'wininet'
    $wingetSettings = Join-Path $env:LOCALAPPDATA "Packages\Microsoft.DesktopAppInstaller_8wekyb3d8bbwe\LocalState\settings.json"
    $parent = Split-Path $wingetSettings
    if (Test-Path $parent) {
        $cfg = [PSCustomObject]@{}
        if (Test-Path $wingetSettings) {
            try {
                # Strip C-style comments if present
                $raw = (Get-Content $wingetSettings -Raw) -replace '(?m)^\s*//.*$', ''
                $cfg = $raw | ConvertFrom-Json
            } catch { $cfg = [PSCustomObject]@{} }
        }
        $net = [PSCustomObject]@{ downloader = "wininet"; doProgressTimeoutInSeconds = 60 }
        $cfg | Add-Member -NotePropertyName "network" -NotePropertyValue $net -Force
        $cfg | Add-Member -NotePropertyName "installBehavior" -NotePropertyValue ([PSCustomObject]@{ disableInstallNotes = $true }) -Force
        $cfg | Add-Member -NotePropertyName "visual" -NotePropertyValue ([PSCustomObject]@{ progressBar = "accent" }) -Force
        $cfg | ConvertTo-Json -Depth 10 | Set-Content -Path $wingetSettings -Encoding UTF8
        Write-Host "  Configured winget fast downloader (wininet) in settings.json"
    }

    if (Get-Command winget -ErrorAction SilentlyContinue) {
        $srcStamp = Join-Path $StateDir "winget-source-updated"
        $needUpdate = $true
        if (Test-Path $srcStamp) {
            $age = ((Get-Date) - (Get-Item $srcStamp).LastWriteTime).TotalHours
            if ($age -lt 24) { $needUpdate = $false }
        }
        if ($needUpdate) {
            Write-Host "  Refreshing winget sources..."
            winget source update --disable-interactivity 2>$null | Out-Null
            Set-Content -Path $srcStamp -Value (Get-Date -Format o)
        }
    }
}

function Get-MissingWingetApps([string[]]$CandidateIds) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { return @() }
    # Single-pass winget list (avoids 30 slow sequential winget invocations)
    $listOut = (winget list --accept-source-agreements --disable-interactivity 2>$null) -join "`n"
    $missing = @()
    foreach ($id in $CandidateIds) {
        if ($listOut -notmatch [regex]::Escape($id)) {
            $missing += $id
        }
    }
    return $missing
}

function Step-InstallApps([string[]]$OnlyIds = @()) {
    if ($SkipApps) { Write-Host "  Skipped apps (-SkipApps)."; return }
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Warning "winget not found. Install 'App Installer' from Microsoft Store and re-run."
        return
    }
    Optimize-WingetSpeed
    $targets = if ($OnlyIds.Count -gt 0) { $OnlyIds } else { Get-MissingWingetApps $DesiredApps }
    if ($targets.Count -eq 0) {
        Write-Host "  All curated winget apps are already installed — skipping."
        return
    }
    Write-Host "  Installing $($targets.Count) missing app(s) via winget (wininet fast downloader)..."
    foreach ($id in $targets) {
        Write-Host "    -> $id"
        winget install --id $id --exact --silent --accept-package-agreements --accept-source-agreements --disable-interactivity 2>$null | Out-Null
    }
}

# ---------------------------------------------------------------------------
# Brave Policies, Parallel GitHub Clones & Sanitized Defaults
# ---------------------------------------------------------------------------
function Get-DriftedBravePolicies {
    $drifted = @()
    $BraveReg = "HKLM:\SOFTWARE\Policies\BraveSoftware\Brave"
    $DebloatJson = Join-Path $RepoRoot "system\etc\brave\policies\managed\debloat-performance.json"
    if (Test-Path $DebloatJson) {
        $pol = Get-Content $DebloatJson -Raw | ConvertFrom-Json
        $cur = Get-ItemProperty $BraveReg -ErrorAction SilentlyContinue
        foreach ($prop in $pol.PSObject.Properties) {
            $expected = if ($prop.Value -is [bool]) { [int]$prop.Value } else { $prop.Value }
            if (-not $cur -or $null -eq $cur.($prop.Name) -or $cur.($prop.Name) -ne $expected) {
                $drifted += $prop.Name
            }
        }
    }
    return $drifted
}

function Step-BravePolicies {
    if (-not $IsAdmin) {
        Write-Warning "Not elevated — skipping HKLM Brave Registry policies (re-run as Administrator)."
        return
    }
    $BraveReg = "HKLM:\SOFTWARE\Policies\BraveSoftware\Brave"
    New-Item -Path $BraveReg -Force | Out-Null
    $DebloatJson = Join-Path $RepoRoot "system\etc\brave\policies\managed\debloat-performance.json"
    $ExtJson     = Join-Path $RepoRoot "system\etc\brave\policies\managed\extensions.json"

    if (Test-Path $DebloatJson) {
        $pol = Get-Content $DebloatJson -Raw | ConvertFrom-Json
        foreach ($prop in $pol.PSObject.Properties) {
            $val = if ($prop.Value -is [bool]) { [int]$prop.Value } else { $prop.Value }
            New-ItemProperty -Path $BraveReg -Name $prop.Name -Value $val -PropertyType DWord -Force | Out-Null
        }
    }
    if (Test-Path $ExtJson) {
        $extPol = Get-Content $ExtJson -Raw | ConvertFrom-Json
        $compact = ($extPol.ExtensionSettings | ConvertTo-Json -Depth 6 -Compress)
        New-ItemProperty -Path $BraveReg -Name "ExtensionSettings" -Value $compact -PropertyType String -Force | Out-Null
    }
    Write-Host "  Applied Brave policies to $BraveReg"
}

function Step-ParallelRepos {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Write-Warning "git not found — skipping parallel repo sync."
        return
    }
    Write-Host "  Running parallel GitHub fetches (Brave local extensions + static aesthetic-wallpapers)..."
    $jobs = @()

    # 1. Parallel clone/pull of all personal GitHub Brave extensions
    $LocalExtCfg = Join-Path $RepoRoot ".config\brave-local-extensions.json"
    $LocalExtDir = Join-Path $env:LOCALAPPDATA "brave-extensions"
    $Entries = @()
    if (Test-Path $LocalExtCfg) {
        New-Item -ItemType Directory -Path $LocalExtDir -Force | Out-Null
        $Entries = (Get-Content $LocalExtCfg -Raw | ConvertFrom-Json).extensions
        foreach ($entry in $Entries) {
            $target = Join-Path $LocalExtDir $entry.name
            $repo = $entry.repo
            $jobs += Start-Job -ScriptBlock {
                param($t, $r)
                if (Test-Path (Join-Path $t ".git")) {
                    git -C $t pull --ff-only 2>$null | Out-Null
                } else {
                    git clone --depth 1 $r $t 2>$null | Out-Null
                }
            } -ArgumentList $target, $repo
        }
    }

    # 2. Parallel blobless sparse-clone of aesthetic-wallpapers (skipping GIFs)
    $WallTarget = Join-Path ([Environment]::GetFolderPath("MyPictures")) "Wallpapers\aesthetic-wallpapers"
    if (-not (Test-Path $WallTarget)) {
        New-Item -ItemType Directory -Path (Split-Path $WallTarget) -Force | Out-Null
        $jobs += Start-Job -ScriptBlock {
            param($wt)
            git clone --depth 1 --filter=blob:none --no-checkout https://github.com/D3Ext/aesthetic-wallpapers.git $wt 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) {
                git -C $wt sparse-checkout set --no-cone '/images/*' '!*.gif' '!*.GIF' 2>$null | Out-Null
                git -C $wt checkout 2>$null | Out-Null
                Get-ChildItem -Path $wt -Recurse -Filter *.gif -File -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
            }
        } -ArgumentList $WallTarget
    }

    if ($jobs.Count -gt 0) {
        Wait-Job -Job $jobs | Out-Null
        Remove-Job -Job $jobs -Force | Out-Null
    }

    # Validate Chromium manifests and build Desktop launcher shortcut
    $LoadedPaths = @()
    foreach ($entry in $Entries) {
        $target = Join-Path $LocalExtDir $entry.name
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
            Write-Host "  Synced $($LoadedPaths.Count) valid GitHub extensions & wallpapers in parallel"
        }
    }
}

function Step-BraveDefaults {
    $DefaultsJson = Join-Path $RepoRoot ".config\brave-profile-defaults.json"
    if (-not (Test-Path $DefaultsJson)) { return }
    if (Get-Process brave -ErrorAction SilentlyContinue) {
        Write-Host "  Brave is running — skipped live Preferences patch (close Brave and re-run to apply)."
        return
    }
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
}

function Step-RuntimeAndPower {
    $GradleDir = Join-Path $env:USERPROFILE ".gradle"
    New-Item -ItemType Directory -Path $GradleDir -Force | Out-Null
    Copy-Item (Join-Path $RepoRoot ".gradle\gradle.properties") (Join-Path $GradleDir "gradle.properties") -Force
    [Environment]::SetEnvironmentVariable("UV_PYTHON_PREFERENCE", "system", "User")

    try {
        powercfg /setdcvalueindex SCHEME_CURRENT 54533251-82be-4824-96c1-47b60b740d00 be337238-0d82-4146-a960-4f3749d470c7 0 | Out-Null
        powercfg /setacvalueindex SCHEME_CURRENT 54533251-82be-4824-96c1-47b60b740d00 be337238-0d82-4146-a960-4f3749d470c7 2 | Out-Null
        powercfg /setactive SCHEME_CURRENT | Out-Null
        Write-Host "  Applied Gradle single-JDK, uv system-Python, and Battery CPU Turbo OFF."
    } catch {
        Write-Warning "Could not update powercfg boost mode: $_"
    }
}

function Step-ProfileAndCleaner {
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

    try {
        $CleanScript = Join-Path $ScriptsDir "clean-system.ps1"
        $Action   = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$CleanScript`""
        $Trigger  = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 2:00PM
        $Settings = New-ScheduledTaskSettingsSet -DisallowDemandStart:$false -StartWhenAvailable -DontStopIfGoingOnBatteries:$false -DisallowStartIfOnBatteries
        Register-ScheduledTask -TaskName "DotfilesWeeklyClean" -Action $Action -Trigger $Trigger -Settings $Settings -Description "Weekly safe cache cleaner from my-rig (AC-only)" -Force | Out-Null
        Write-Host "  Installed PowerShell profile & AC-only weekly cleaner task."
    } catch {
        Write-Warning "Could not register scheduled task (try running elevated): $_"
    }
}

function Step-Privacy {
    if ($HardenPrivacy) {
        & (Join-Path $PSScriptRoot "privacy-permissions.ps1") -Harden
    } else {
        & (Join-Path $PSScriptRoot "privacy-permissions.ps1") -ReportOnly
    }
}

# ---------------------------------------------------------------------------
# Multi-Run Drift Detection Mode
# ---------------------------------------------------------------------------
function Invoke-DriftMode {
    Write-Host "==> Previous setup completed — checking for uninstalled apps or changed configs..." -ForegroundColor Cyan
    $missingApps = if (-not $SkipApps) { Get-MissingWingetApps $DesiredApps } else { @() }
    $driftedPol  = Get-DriftedBravePolicies

    $driftedFiles = @()
    $gradleDst = Join-Path $env:USERPROFILE ".gradle\gradle.properties"
    $gradleSrc = Join-Path $RepoRoot ".gradle\gradle.properties"
    if (-not (Test-Path $gradleDst) -or ((Get-FileHash $gradleDst).Hash -ne (Get-FileHash $gradleSrc).Hash)) {
        $driftedFiles += ".gradle\gradle.properties"
    }
    $ps7Prof = Join-Path ([Environment]::GetFolderPath("MyDocuments")) "PowerShell\Microsoft.PowerShell_profile.ps1"
    $psSrc   = Join-Path $PSScriptRoot "profile.ps1"
    if (-not (Test-Path $ps7Prof) -or ((Get-FileHash $ps7Prof).Hash -ne (Get-FileHash $psSrc).Hash)) {
        $driftedFiles += "PowerShell profile.ps1"
    }
    $taskMissing = $null -eq (Get-ScheduledTask -TaskName "DotfilesWeeklyClean" -ErrorAction SilentlyContinue)
    $wallTarget  = Join-Path ([Environment]::GetFolderPath("MyPictures")) "Wallpapers\aesthetic-wallpapers"
    $wallMissing = -not (Test-Path $wallTarget)

    $totalDrift = $missingApps.Count + $driftedPol.Count + $driftedFiles.Count + ([int]$taskMissing) + ([int]$wallMissing)
    if ($totalDrift -eq 0) {
        Write-Host "Already up to date — no apps uninstalled and no configs changed. Nothing to do." -ForegroundColor Green
        return
    }

    Write-Host "`nDetected changes since last run:" -ForegroundColor Yellow
    if ($missingApps.Count -gt 0)  { Write-Host "  * Missing apps ($($missingApps.Count)): $($missingApps -join ', ')" }
    if ($driftedPol.Count -gt 0)   { Write-Host "  * Changed/missing Brave policies ($($driftedPol.Count)): $($driftedPol -join ', ')" }
    if ($driftedFiles.Count -gt 0) { Write-Host "  * Changed/missing configs: $($driftedFiles -join ', ')" }
    if ($taskMissing)              { Write-Host "  * Weekly cleaner task missing: DotfilesWeeklyClean" }
    if ($wallMissing)              { Write-Host "  * Missing aesthetic-wallpapers" }

    if ($Check) {
        Write-Host "`n(Read-only -Check mode; re-run without -Check to selectively restore.)" -ForegroundColor Gray
        return
    }

    if ($missingApps.Count -gt 0 -and (Confirm-Action "Reinstall ONLY the $($missingApps.Count) missing app(s)?")) {
        Step-InstallApps -OnlyIds $missingApps
    }
    if ($driftedPol.Count -gt 0 -and (Confirm-Action "Restore changed Brave Registry policies?")) {
        Step-BravePolicies
    }
    if (($driftedFiles.Count -gt 0 -or $taskMissing) -and (Confirm-Action "Restore changed config files / scheduled task?")) {
        Step-RuntimeAndPower
        Step-ProfileAndCleaner
    }
    if ($wallMissing -and (Confirm-Action "Fetch missing aesthetic-wallpapers (excluding GIFs)?")) {
        Step-ParallelRepos
    }
    Write-Host "`nSelective restore complete!" -ForegroundColor Green
}

# ---------------------------------------------------------------------------
# Aesthetic ANSI TUI Dashboard (Zero External Modules — Live Speed, ETA & %)
# ---------------------------------------------------------------------------
$script:TuiSteps = @(
    @{ Key = "apps";            Title = "Fast winget Setup & Curated Apps";                 Weight = 45; Status = "pending"; Dur = 0.0 },
    @{ Key = "brave_policies";  Title = "Brave Debloat, Energy Saver & Web Store Policies"; Weight = 8;  Status = "pending"; Dur = 0.0 },
    @{ Key = "parallel_repos";  Title = "Parallel GitHub Brave Extensions & Wallpapers";    Weight = 25; Status = "pending"; Dur = 0.0 },
    @{ Key = "brave_defaults";  Title = "Sanitized Brave UI & Adblock Defaults";            Weight = 7;  Status = "pending"; Dur = 0.0 },
    @{ Key = "runtime_power";   Title = "Gradle Single-JDK, uv & Battery CPU Turbo OFF";    Weight = 7;  Status = "pending"; Dur = 0.0 },
    @{ Key = "profile_cleaner"; Title = "PowerShell Live Profile, Cleaner Task & Privacy";  Weight = 8;  Status = "pending"; Dur = 0.0 }
)
$script:TuiLogs = [System.Collections.Generic.List[string]]::new()
$script:TuiStart = Get-Date
$script:LastRxBytes = 0
$script:LastRxTime = Get-Date
$script:NetSpeedBps = 0.0

function Get-WinNetRxBytes {
    try {
        $sum = (Get-NetAdapterStatistics -ErrorAction SilentlyContinue | Measure-Object -Property ReceivedBytes -Sum).Sum
        return [int64]($sum ?? 0)
    } catch { return 0 }
}

function Format-Duration([double]$Sec) {
    $s = [math]::Max(0, [int]$Sec)
    $m = [math]::Floor($s / 60); $r = $s % 60
    return ("{0:00}m {1:00}s" -f $m, $r)
}

function Format-Speed([double]$Bps) {
    if ($Bps -ge 1MB) { return ("{0,5:N2} MB/s" -f ($Bps / 1MB)) }
    if ($Bps -ge 1KB) { return ("{0,5:N1} KB/s" -f ($Bps / 1KB)) }
    return ("{0,5:N0} B/s " -f $Bps)
}

function Render-WinTui([string]$ActiveNote = "") {
    if ($NoTui) { return }
    if ($ActiveNote) {
        $script:TuiLogs.Add($ActiveNote)
        while ($script:TuiLogs.Count -gt 6) { $script:TuiLogs.RemoveAt(0) }
    }
    $now = Get-Date
    $dt = ($now - $script:LastRxTime).TotalSeconds
    if ($dt -ge 0.4) {
        $rx = Get-WinNetRxBytes
        $delta = [math]::Max(0, $rx - $script:LastRxBytes)
        $script:NetSpeedBps = ($delta / $dt) * 0.65 + $script:NetSpeedBps * 0.35
        $script:LastRxBytes = $rx; $script:LastRxTime = $now
    }

    $totalW = ($script:TuiSteps | Measure-Object -Property Weight -Sum).Sum
    $doneW = 0.0
    $doneCnt = 0
    foreach ($st in $script:TuiSteps) {
        if ($st.Status -in @("done", "skipped")) { $doneW += $st.Weight; $doneCnt++ }
        elseif ($st.Status -eq "running") { $doneW += $st.Weight * 0.45 }
    }
    $pct = [math]::Min(100.0, ($doneW / [math]::Max(1, $totalW)) * 100.0)
    $elapsed = ($now - $script:TuiStart).TotalSeconds
    $etaStr = if ($pct -ge 99.5) { "00m 00s" } elseif ($pct -gt 4.0) { "~" + (Format-Duration ($elapsed * (100.0 - $pct) / $pct)) } else { "estimating..." }

    $e = [char]27
    $rst = "$e[0m"; $b = "$e[1m"; $acc = "$e[38;2;180;190;254m"; $grn = "$e[38;2;166;227;161m"
    $ylw = "$e[38;2;249;226;175m"; $cyn = "$e[38;2;137;220;235m"; $sub = "$e[38;2;155;162;186m"
    $mut = "$e[38;2;104;110;132m"; $brd = "$e[38;2;88;91;112m"; $txt = "$e[38;2;230;232;245m"

    $barW = 46
    $filled = [int][math]::Round(($pct / 100.0) * $barW)
    $bar = "$acc" + ("#" * $filled) + "$mut" + ("-" * ($barW - $filled)) + "$rst"

    $buf = @()
    $buf += "$brd+--- $b${acc}my-rig$rst $sub(Windows 10/11 Setup Engine)$brd -------------------------------+$rst"
    $buf += ("$brd|$rst  [$bar]  $b$txt{0,5:N1}%$rst  ($cyn$doneCnt/$($script:TuiSteps.Count)$rst)" -f $pct)
    $buf += "$brd|$rst  ${sub}Elapsed:$rst $txt$(Format-Duration $elapsed)$rst  $mut|$rst  ${sub}Remaining:$rst $ylw$etaStr$rst  $mut|$rst  ${sub}Speed:$rst $grn$(Format-Speed $script:NetSpeedBps)$rst"
    $buf += "$brd+--- ${sub}PIPELINE$brd ------------------------------------------------------------+$rst"
    $i = 1
    foreach ($st in $script:TuiSteps) {
        $mark = switch ($st.Status) {
            "done"    { "${grn}[OK]$rst" }
            "skipped" { "${cyn}[>>]$rst" }
            "running" { "${ylw}[..]$rst" }
            default   { "${mut}[  ]$rst" }
        }
        $dur = if ($st.Status -eq "done") { "$mut($([math]::Round($st.Dur,1))s)$rst" } elseif ($st.Status -eq "skipped") { "${cyn}resumed$rst" } else { "" }
        $buf += ("$brd|$rst  $mark $i. {0,-52} $dur" -f $st.Title)
        $i++
    }
    $buf += "$brd+--- ${sub}LIVE ACTIVITY$brd -------------------------------------------------------+$rst"
    for ($j = 0; $j -lt 6; $j++) {
        $ln = if ($j -lt $script:TuiLogs.Count) { "  > " + $script:TuiLogs[$j] } else { "" }
        $buf += "$brd|$rst $sub$ln$rst"
    }
    $buf += "$brd+--- ${mut}Ctrl+C safely pauses (auto-resumes next run)$brd -----------------------+$rst"

    [Console]::Write("$e[2J$e[H" + ($buf -join "`n") + "`n")
}

# ---------------------------------------------------------------------------
# Main Entrypoint
# ---------------------------------------------------------------------------
$script:LastRxBytes = Get-WinNetRxBytes
$script:LastRxTime = Get-Date

if ($Demo) {
    foreach ($st in $script:TuiSteps) {
        $st.Status = "running"
        Render-WinTui "Simulating: $($st.Title)..."
        Start-Sleep -Milliseconds 350
        $st.Status = "done"; $st.Dur = 0.4
    }
    Render-WinTui "Demo complete!"
    exit 0
}

if ($Check -or (Test-StepDone "__completed__")) {
    Write-Host "==> my-rig Windows Bootstrap (Repo: $RepoRoot | Admin: $IsAdmin)" -ForegroundColor Cyan
    Invoke-DriftMode
    exit 0
}

foreach ($st in $script:TuiSteps) {
    if (Test-StepDone $st.Key) { $st.Status = "skipped" }
}

function Invoke-CheckpointedStep([string]$Key, [string]$Label, [scriptblock]$Body) {
    $entry = $script:TuiSteps | Where-Object { $_.Key -eq $Key } | Select-Object -First 1
    if (Test-StepDone $Key) {
        if ($entry) { $entry.Status = "skipped" }
        if ($NoTui) { Write-Host "==> [SKIP - already completed] $Label" -ForegroundColor DarkGray }
        else { Render-WinTui "Skipped (already done): $Label" }
        return
    }
    $t0 = Get-Date
    if ($entry) { $entry.Status = "running" }
    if ($NoTui) { Write-Host "==> [RUN] $Label" -ForegroundColor Cyan }
    else { Render-WinTui "Running: $Label" }
    & $Body
    Set-StepDone $Key
    if ($entry) { $entry.Status = "done"; $entry.Dur = ((Get-Date) - $t0).TotalSeconds }
    Render-WinTui "Completed: $Label"
}

try {
    Render-WinTui "Initialized my-rig Windows Bootstrap (Admin: $IsAdmin)"
    Invoke-CheckpointedStep "apps"            "1/6 Fast winget setup & missing curated apps"         { Step-InstallApps }
    Invoke-CheckpointedStep "brave_policies"  "2/6 Brave debloat, Energy Saver & Web Store policies" { Step-BravePolicies }
    Invoke-CheckpointedStep "parallel_repos"  "3/6 Parallel GitHub Brave extensions & wallpapers"    { Step-ParallelRepos }
    Invoke-CheckpointedStep "brave_defaults"  "4/6 Sanitized Brave UI & adblock defaults"            { Step-BraveDefaults }
    Invoke-CheckpointedStep "runtime_power"   "5/6 Gradle single-JDK, uv & Battery CPU Turbo OFF"    { Step-RuntimeAndPower }
    Invoke-CheckpointedStep "profile_cleaner" "6/6 PowerShell live profile, cleaner task & privacy"  { Step-ProfileAndCleaner; Step-Privacy }

    Set-StepDone "__completed__"
    Render-WinTui "All setup steps finished cleanly!"
    Write-Host "`n==> Windows Bootstrap Complete! Checkpoint saved (re-runs will only check for drift)." -ForegroundColor Green
    Write-Host "    Commands in new terminals: clean-preview, clean-system, runtime-audit, privacy-audit" -ForegroundColor Gray
} catch {
    Write-Warning "Paused/interrupted — completed steps are saved in $StateFile. Re-run bootstrap.ps1 to resume."
    throw
}
