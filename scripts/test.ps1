$ErrorActionPreference='Stop'
Push-Location "$PSScriptRoot\.."
$previous=$env:PYTHONPATH
$previousAppData=$env:APPDATA
try {
    $env:PYTHONPATH="$PWD\app"
    $env:APPDATA="$PWD\.build\test-data"
    $python="$PWD\.venv\Scripts\python.exe"
    foreach ($suite in 'test_protocol','test_usage_map','test_controller') {
        if ($suite -eq 'test_controller') {
            & $python -m unittest discover -s tests -p test_controller.py
        } else {
            & $python "tests\$suite.py"
        }
        if ($LASTEXITCODE) { throw "Failed $suite" }
    }
} finally {
    $env:APPDATA=$previousAppData
    $env:PYTHONPATH=$previous
    Pop-Location
}
