# run_convergence_test.ps1
# Runs all 15 Monte Carlo convergence test configurations
# Uses run_awake.py to prevent Windows from sleeping
# Expected runtime: ~1.5 hours (15 runs x ~6 min each)

Write-Host "=============================================="
Write-Host "Monte Carlo Convergence Test"
Write-Host "3 architectures x 5 seeds = 15 runs"
Write-Host "=============================================="
Write-Host ""

# Create output directory
New-Item -ItemType Directory -Force -Path "results\convergence_test" | Out-Null

# Track start time
$StartTime = Get-Date

# Get all config files
$configs = Get-ChildItem -Path "configurations\convergence_configs\convergence_*.yaml"

Write-Host "Found $($configs.Count) config files to run"
Write-Host ""

foreach ($config in $configs) {
    Write-Host ""
    Write-Host "----------------------------------------------"
    Write-Host "Running: $($config.Name)"
    Write-Host "----------------------------------------------"
    python src/run_awake.py $config.FullName
}

# Calculate elapsed time
$EndTime = Get-Date
$Elapsed = $EndTime - $StartTime
$Minutes = [math]::Floor($Elapsed.TotalMinutes)
$Seconds = $Elapsed.Seconds

Write-Host ""
Write-Host "=============================================="
Write-Host "Convergence test complete!"
Write-Host "Total runtime: ${Minutes}m ${Seconds}s"
Write-Host "=============================================="
Write-Host ""
Write-Host "Results saved to: results\main_runs\"
Write-Host "Run the analysis script next:"
Write-Host "  python scripts\analyze_convergence.py"
