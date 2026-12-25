<#
.SYNOPSIS
  Safe automated cache cleaner for Windows 10/11 (mirrors Linux cosmic-auto-clean).
  NEVER touches Documents, Downloads, Desktop, Pictures, Obsidian, KeePass, Android,
  or browser logins/cookies/bookmarks/history.

.USAGE
  .\clean-system.ps1 -DryRun   # Preview what would be freed
  .\clean-system.ps1           # Clean safely
#>

[CmdletBinding()]
param(
    [switch]$DryRun
)

$ErrorActionPreference = "SilentlyContinue"
$TotalFreed = [int64]0

function Remove-OldFiles {
    param([string]$Path, [int]$Days, [string]$Label)
    if (-not (Test-Path $Path)) { return }
    $cutoff = (Get-Date).AddDays(-$Days)
    $files = Get-ChildItem -Path $Path -Recurse -File -Force | Where-Object { $_.LastWriteTime -lt $cutoff }
    $bytes = ($files | Measure-Object -Property Length -Sum).Sum
    if (-not $bytes) { $bytes = 0 }
    if ($bytes -gt 0) {
        $mb = [math]::Round($bytes / 1MB, 1)
        if ($DryRun) {
            Write-Host "  [DRY-RUN] $Label ($Path): would free $mb MB ($($files.Count) files > ${Days}d)" -ForegroundColor Yellow
        } else {
            $files | Remove-Item -Force -ErrorAction SilentlyContinue
            Write-Host "  [CLEANED] $Label: freed $mb MB" -ForegroundColor Green
        }
        $script:TotalFreed += $bytes
    }
}

Write-Host "==> Windows Safe Cache Cleaner $(if ($DryRun) {'(DRY RUN)'})" -ForegroundColor Cyan

# 1. User & Windows Temp files older than 7 days
Remove-OldFiles -Path $env:TEMP -Days 7 -Label "User Temp"
Remove-OldFiles -Path "$env:SystemRoot\Temp" -Days 7 -Label "Windows Temp"

# 2. Stale developer caches older than 30 days (safe to re-download)
Remove-OldFiles -Path "$env:USERPROFILE\.gradle\caches" -Days 30 -Label "Gradle Caches"
Remove-OldFiles -Path "$env:USERPROFILE\.gradle\wrapper\dists" -Days 45 -Label "Stale Gradle Wrappers"
Remove-OldFiles -Path "$env:USERPROFILE\.m2\repository" -Days 60 -Label "Maven Cache"
Remove-OldFiles -Path "$env:LOCALAPPDATA\npm-cache" -Days 30 -Label "npm Cache"
Remove-OldFiles -Path "$env:LOCALAPPDATA\pip\Cache" -Days 30 -Label "pip Cache"
Remove-OldFiles -Path "$env:LOCALAPPDATA\uv\cache" -Days 30 -Label "uv Cache"
Remove-OldFiles -Path "$env:USERPROFILE\.cargo\registry\cache" -Days 45 -Label "Cargo Registry Cache"

# 3. Brave HTTP Cache_Data ONLY if > 500 MB (never touches logins/cookies/bookmarks)
$BraveCache = "$env:LOCALAPPDATA\BraveSoftware\Brave-Browser\User Data\Default\Cache\Cache_Data"
if ((Test-Path $BraveCache) -and -not (Get-Process brave -ErrorAction SilentlyContinue)) {
    $bSize = (Get-ChildItem $BraveCache -Recurse -File | Measure-Object Length -Sum).Sum
    if ($bSize -gt 500MB) {
        $mb = [math]::Round($bSize / 1MB, 1)
        if ($DryRun) {
            Write-Host "  [DRY-RUN] Brave HTTP Cache: would free $mb MB" -ForegroundColor Yellow
        } else {
            Remove-Item "$BraveCache\*" -Recurse -Force -ErrorAction SilentlyContinue
            Write-Host "  [CLEANED] Brave HTTP Cache: freed $mb MB" -ForegroundColor Green
        }
        $TotalFreed += $bSize
    }
}

# 4. Windows Delivery Optimization & Thumbnail Cache (only if elevated)
$IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if ($IsAdmin -and -not $DryRun) {
    Remove-OldFiles -Path "$env:SystemRoot\SoftwareDistribution\DeliveryOptimization\Cache" -Days 7 -Label "Delivery Optimization"
    Write-Host "  Running safe WinSxS component cleanup (DISM)..."
    Start-Process -FilePath "dism.exe" -ArgumentList "/Online /Cleanup-Image /StartComponentCleanup" -Wait -NoNewWindow -ErrorAction SilentlyContinue
}

$TotalMB = [math]::Round($TotalFreed / 1MB, 1)
Write-Host "==> Total $(if ($DryRun) {'reclaimable'} else {'freed'}): $TotalMB MB" -ForegroundColor Cyan
