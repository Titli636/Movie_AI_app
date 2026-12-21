$ErrorActionPreference = 'Stop'
if (-not $env:FLASK_SECRET_KEY) {
    Write-Error 'Set FLASK_SECRET_KEY in this PowerShell window before starting the app.'
    exit 1
}
python app.py
