# FishSlayer refresh: pull new DNR surveys, rebuild scores + web data.
# Re-fetches anything cached more than 90 days ago; new lakes/surveys are picked up automatically.
Set-Location $PSScriptRoot
py pipeline\fetch.py --max-age 90
py pipeline\stocking.py
py pipeline\build.py
py pipeline\forecast.py
Write-Host "Done. Tableau: data\out\lakes_scored.csv  |  Web map: web\ (republish the artifact)"
