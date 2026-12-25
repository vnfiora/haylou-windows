$ErrorActionPreference='Stop'
Push-Location "$PSScriptRoot\..\app"
try {
 $client= & ..\.venv\Scripts\python.exe -c "from flet_desktop import ensure_client_cached;print(ensure_client_cached()/'flet')"
 if ($LASTEXITCODE -or !(Test-Path "$client\flet.exe")) {throw "Missing Flet client"}
 & ..\.venv\Scripts\python.exe -m PyInstaller --onedir --windowed --name 'Haylou S40' --workpath ..\.build --distpath ..\.dist --specpath ..\.build --icon "$PWD\assets\s40.ico" --add-data "$PWD\assets;assets" --add-data "$client;flet-client" --collect-all flet --collect-all flet_desktop --collect-all winrt --hidden-import pystray._win32 --hidden-import PIL.ImageFont --hidden-import win32timezone --hidden-import win32com.client "$PWD\haylou_flet.py"
 if ($LASTEXITCODE) {throw 'Falha ao empacotar'}
} finally { Pop-Location }

