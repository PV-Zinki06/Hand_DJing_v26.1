# ConMusic 실행 스크립트 (Windows / PowerShell)
# 사용법: PowerShell에서 .\run.ps1  또는  run.bat 더블클릭

$ErrorActionPreference = "Continue"
Write-Host "ConMusic 프로젝트를 시작합니다..."

# 프로젝트 폴더로 이동 (어디서 실행해도 동작하도록)
Set-Location -LiteralPath $PSScriptRoot

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

# 1. 가상환경이 없으면 Python 3.11로 새로 만든다
if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host "가상환경(.venv)이 없어 Python 3.11로 새로 만듭니다..."
    & py -3.11 -m venv .venv
    if ($LASTEXITCODE -ne 0) {
        Write-Host "❌ Python 3.11을 찾을 수 없습니다. https://www.python.org 에서 3.11을 설치해 주세요." -ForegroundColor Red
        Read-Host "Enter를 누르면 닫힙니다"
        exit 1
    }
}

Write-Host "Python 버전: $(& $venvPython --version)"

# 2. 필요한 패키지 확인, 없으면 설치
#    (requirements.txt에는 Windows에서 설치가 안 되는 Mac용 패키지가 섞여 있어
#     앱이 실제로 쓰는 패키지만 설치한다)
Write-Host "패키지 설치 상태를 확인합니다..."
& $venvPython -c "import mediapipe, cv2, numpy, scipy, sounddevice, PySide6" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "일부 패키지가 없어 설치합니다. 처음 한 번은 몇 분 걸릴 수 있습니다..."
    & $venvPython -m pip install PySide6==6.9.0 mediapipe==0.10.21 numpy==1.26.4 scipy==1.15.2 sounddevice==0.5.1
    if ($LASTEXITCODE -ne 0) {
        Write-Host "❌ 패키지 설치에 실패했습니다. 위 오류 메시지를 확인해 주세요." -ForegroundColor Red
        Read-Host "Enter를 누르면 닫힙니다"
        exit 1
    }
}
Write-Host "✅ 모든 패키지가 정상적으로 설치되어 있습니다."

# 3. 프로그램 실행
Write-Host "프로그램을 실행합니다..."
$env:PYTHONIOENCODING = "utf-8"
& $venvPython (Join-Path $PSScriptRoot "scr\swtask.py")
