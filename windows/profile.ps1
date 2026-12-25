# =============================================================================
# Windows PowerShell Profile — Mirrors Linux Kitty/Zsh UX
# - Live history dropdown menu as you type (PSReadLine ListView, no Tab needed)
# - Ctrl+Up / Ctrl+Down step through full chronological history
# - zoxide smart cd + Dotfiles maintenance commands
# =============================================================================

if (Get-Module -ListAvailable -Name PSReadLine) {
    Import-Module PSReadLine
    Set-PSReadLineOption -PredictionSource HistoryAndPlugin
    Set-PSReadLineOption -PredictionViewStyle ListView
    Set-PSReadLineOption -EditMode Windows
    Set-PSReadLineOption -HistoryNoDuplicates:$true
    Set-PSReadLineOption -MaximumHistoryCount 50000

    # Tab cycles menu; Ctrl+Up / Ctrl+Down step through full command history
    Set-PSReadLineKeyHandler -Key Tab -Function MenuComplete
    Set-PSReadLineKeyHandler -Key Ctrl+UpArrow -Function PreviousHistory
    Set-PSReadLineKeyHandler -Key Ctrl+DownArrow -Function NextHistory
}

# Zoxide smart cd
if (Get-Command zoxide -ErrorAction SilentlyContinue) {
    Invoke-Expression (& { (zoxide init powershell --cmd cd | Out-String) })
}

# Helpful aliases mirroring Linux Dotfiles
$DotScripts = Join-Path $env:LOCALAPPDATA "dotfiles-scripts"
function clean-preview { & (Join-Path $DotScripts "clean-system.ps1") -DryRun }
function clean-system  { & (Join-Path $DotScripts "clean-system.ps1") }
function runtime-audit { & (Join-Path $DotScripts "runtime-audit.ps1") @args }
function privacy-audit { & (Join-Path $DotScripts "privacy-permissions.ps1") -ReportOnly }
function privacy-harden { & (Join-Path $DotScripts "privacy-permissions.ps1") -Harden }
