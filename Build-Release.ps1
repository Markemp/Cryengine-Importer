# Build the release zip for the Cryengine Importer Blender addon:
# dist\io_cryengine_importer-<bl_info version>.zip, from the committed files
# at HEAD (no __pycache__ or local test files, forward-slash paths).
$Match = Select-String -Path "$PSScriptRoot\io_cryengine_importer\__init__.py" -Pattern '"version":\s*\((\d+),\s*(\d+),\s*(\d+)\)'
if (-not $Match) {
    Write-Host "Error: bl_info version not found in __init__.py" -ForegroundColor Red
    exit 1
}
$Version = ($Match.Matches[0].Groups[1..3] | ForEach-Object Value) -join "."

New-Item -ItemType Directory -Path "$PSScriptRoot\dist" -Force | Out-Null
$ZipFile = "$PSScriptRoot\dist\io_cryengine_importer-$Version.zip"
git -C $PSScriptRoot archive --format=zip -o $ZipFile HEAD io_cryengine_importer
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Built $ZipFile from HEAD" -ForegroundColor Green
