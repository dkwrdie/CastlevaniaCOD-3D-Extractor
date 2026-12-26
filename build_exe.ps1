# Build standalone Windows executable (CastlevaniaCOD_Extractor.exe) with PyInstaller
# Requires: Python 3.10+ and `pip install pyinstaller`
param(
    [string]$OutDir = "dist"
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Work = Join-Path $env:TEMP "cod_extractor_pyi_work"
$Spec = Join-Path $env:TEMP "cod_extractor_pyi_spec"
$Dist = if ([IO.Path]::IsPathRooted($OutDir)) { $OutDir } else { Join-Path $Root $OutDir }

python -m PyInstaller `
    --noconfirm --clean --onefile --windowed `
    --name "CastlevaniaCOD_Extractor" `
    --icon (Join-Path $Root "castlevania.ico") `
    --add-data "$(Join-Path $Root 'castlevania.ico');." `
    --paths $Root `
    --distpath $Dist `
    --workpath $Work `
    --specpath $Spec `
    (Join-Path $Root "castlevania_extractor_gui.py")

Write-Host "[OK] Built: $(Join-Path $Dist 'CastlevaniaCOD_Extractor.exe')"
