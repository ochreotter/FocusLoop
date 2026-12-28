$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path "dist/FocusLoop/FocusLoop.exe").Path
$process = Start-Process -FilePath $exe -ArgumentList '--check-update-connection' -PassThru
if (-not $process.WaitForExit(90000)) {
    Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
    throw 'Packaged HTTPS update check timed out'
}
if ($process.ExitCode -ne 0) {
    throw "Packaged HTTPS update check failed (exit code $($process.ExitCode))"
}
Write-Host 'Packaged HTTPS update check passed'
