<#
.SYNOPSIS
  Interactive duplicate runtime auditor for Windows (mirrors Linux runtime-audit).
  Finds duplicate JDKs, Gradle wrappers, Python installs, and Node versions without AI.
#>

[CmdletBinding()]
param([switch]$ReportOnly)

function Get-DirMB($p) {
    if (-not (Test-Path $p)) { return 0 }
    $sum = (Get-ChildItem $p -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
    return [math]::Round(($sum ?? 0) / 1MB, 1)
}

Write-Host "`n=== WINDOWS RUNTIME DUPLICATE AUDIT ===" -ForegroundColor Cyan

$Targets = @(
    @{ Name = "Gradle Downloaded JDKs"; Path = "$env:USERPROFILE\.gradle\jdks" },
    @{ Name = "Gradle Wrappers";        Path = "$env:USERPROFILE\.gradle\wrapper\dists" },
    @{ Name = "uv Managed Pythons";     Path = "$env:APPDATA\uv\python" },
    @{ Name = "nvm-windows Nodes";      Path = "$env:APPDATA\nvm" },
    @{ Name = "fnm Node Versions";      Path = "$env:APPDATA\fnm\node-versions" }
)

foreach ($t in $Targets) {
    if (Test-Path $t.Path) {
        $dirs = Get-ChildItem $t.Path -Directory -ErrorAction SilentlyContinue
        if ($dirs.Count -gt 0) {
            Write-Host "`n[$($t.Name)] ($($t.Path))" -ForegroundColor Yellow
            foreach ($d in $dirs) {
                $mb = Get-DirMB $d.FullName
                Write-Host ("  - {0,-42} {1,7} MB" -f $d.Name, $mb)
                if (-not $ReportOnly) {
                    $ans = Read-Host "    Remove '$($d.Name)' ($mb MB)? [y/N]"
                    if ($ans -match '^[yY]$') {
                        Remove-Item $d.FullName -Recurse -Force -ErrorAction SilentlyContinue
                        Write-Host "    Removed." -ForegroundColor Green
                    }
                }
            }
        }
    }
}

Write-Host "`n=== SYSTEM JAVA / PYTHON / NODE ===" -ForegroundColor Cyan
foreach ($cmd in @("java -version", "python --version", "node --version", "uv --version")) {
    $bin = $cmd.Split()[0]
    if (Get-Command $bin -ErrorAction SilentlyContinue) {
        Write-Host "  $bin -> $((Get-Command $bin).Source)"
    }
}
