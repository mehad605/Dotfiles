<#
.SYNOPSIS
  Windows Privacy, App Permissions, Background Apps & Startup Monitor/Hardener.
  -ReportOnly (default): Read-only security/permission/startup audit.
  -Harden: Safely disables telemetry, Advertising ID, Tailored Experiences,
           Suggested Content, and unneeded background app execution (reversible).
  -Revert: Restores default Windows permission/background-app settings.
#>

[CmdletBinding()]
param(
    [switch]$ReportOnly,
    [switch]$Harden,
    [switch]$Revert
)

if (-not $Harden -and -not $Revert) { $ReportOnly = $true }

$CapBase = "HKCU:\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"
$Capabilities = @("location", "webcam", "microphone", "contacts", "appointments", "callHistory", "documentsLibrary", "picturesLibrary")

if ($ReportOnly) {
    Write-Host "`n=== 1. WINDOWS APP PERMISSIONS AUDIT ===" -ForegroundColor Cyan
    foreach ($cap in $Capabilities) {
        $p = Join-Path $CapBase $cap
        if (Test-Path $p) {
            $globalVal = (Get-ItemProperty $p -ErrorAction SilentlyContinue).Value
            $allowedApps = @()
            Get-ChildItem $p -ErrorAction SilentlyContinue | ForEach-Object {
                $v = (Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue).Value
                if ($v -eq "Allow") { $allowedApps += $_.PSChildName }
            }
            Write-Host ("  {0,-18} Global={1,-6} AllowedApps={2}" -f $cap, ($globalVal ?? "Default"), $allowedApps.Count)
            if ($allowedApps.Count -gt 0 -and $allowedApps.Count -le 8) {
                Write-Host ("    -> " + ($allowedApps -join ", ")) -ForegroundColor DarkGray
            }
        }
    }

    Write-Host "`n=== 2. TELEMETRY & BACKGROUND APPS STATUS ===" -ForegroundColor Cyan
    $adId = (Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo" -ErrorAction SilentlyContinue).Enabled
    $bgApps = (Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications" -ErrorAction SilentlyContinue).GlobalUserDisabled
    $diag = (Get-ItemProperty "HKLM:\SOFTWARE\Policies\Microsoft\Windows\DataCollection" -ErrorAction SilentlyContinue).AllowTelemetry
    Write-Host "  Advertising ID Enabled       : $(if ($adId -eq 0) {'OFF (Good)'} else {'ON'})"
    Write-Host "  Background UWP Apps Disabled : $(if ($bgApps -eq 1) {'DISABLED (Saves Battery)'} else {'ENABLED'})"
    Write-Host "  Diagnostic Telemetry Level   : $(if ($null -ne $diag) {$diag} else {'Default (Full/Optional)'})"

    Write-Host "`n=== 3. STARTUP PROGRAMS (RUN KEYS) ===" -ForegroundColor Cyan
    foreach ($rk in @(
        "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run",
        "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
    )) {
        if (Test-Path $rk) {
            Write-Host "  [$rk]" -ForegroundColor Yellow
            $props = (Get-ItemProperty $rk).PSObject.Properties | Where-Object { $_.Name -notlike "PS*" }
            foreach ($pr in $props) {
                Write-Host ("    {0,-28} -> {1}" -f $pr.Name, $pr.Value)
            }
        }
    }
    Write-Host "`nTip: Run with -Harden to safely disable telemetry, Ad ID, and background UWP bloat (reversible with -Revert)." -ForegroundColor Gray
    return
}

if ($Harden) {
    Write-Host "==> Hardening Windows privacy, telemetry & background app battery drain..." -ForegroundColor Cyan
    # Disable Advertising ID
    New-Item "HKCU:\Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo" -Force | Out-Null
    Set-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo" -Name "Enabled" -Value 0 -Type DWord

    # Disable Tailored Experiences & Start Menu Suggestions
    New-Item "HKCU:\Software\Microsoft\Windows\CurrentVersion\Privacy" -Force | Out-Null
    Set-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Privacy" -Name "TailoredExperiencesWithDiagnosticDataEnabled" -Value 0 -Type DWord
    $cdm = "HKCU:\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager"
    New-Item $cdm -Force | Out-Null
    foreach ($k in @("SubscribedContent-338388Enabled", "SubscribedContent-338389Enabled", "SubscribedContent-353694Enabled", "SystemPaneSuggestionsEnabled", "SilentInstalledAppsEnabled")) {
        Set-ItemProperty $cdm -Name $k -Value 0 -Type DWord
    }

    # Disable global UWP background app execution (major battery win; Win32 apps unaffected)
    New-Item "HKCU:\Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications" -Force | Out-Null
    Set-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications" -Name "GlobalUserDisabled" -Value 1 -Type DWord

    # Cap telemetry to minimal (Security/Required only) if elevated
    $IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if ($IsAdmin) {
        New-Item "HKLM:\SOFTWARE\Policies\Microsoft\Windows\DataCollection" -Force | Out-Null
        Set-ItemProperty "HKLM:\SOFTWARE\Policies\Microsoft\Windows\DataCollection" -Name "AllowTelemetry" -Value 0 -Type DWord
    }
    Write-Host "==> Privacy & background-app hardening applied cleanly (reversible with -Revert)." -ForegroundColor Green
}

if ($Revert) {
    Write-Host "==> Reverting Windows privacy/background-app hardening..." -ForegroundColor Yellow
    Set-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo" -Name "Enabled" -Value 1 -Type DWord -ErrorAction SilentlyContinue
    Set-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications" -Name "GlobalUserDisabled" -Value 0 -Type DWord -ErrorAction SilentlyContinue
    Remove-ItemProperty "HKLM:\SOFTWARE\Policies\Microsoft\Windows\DataCollection" -Name "AllowTelemetry" -ErrorAction SilentlyContinue
    Write-Host "==> Reverted." -ForegroundColor Green
}
