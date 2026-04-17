#!/bin/bash
# ConMusic 프로젝트 실행 스크립트

echo "ConMusic 프로젝트를 시작합니다..."

# 프로젝트 디렉토리로 이동
cd "$(dirname "$0")"

# 가상환경 활성화
echo "가상환경을 활성화합니다..."
source venv/bin/activate

# Python 버전 확인
echo "Python 버전: $(python3 --version)"

# 필요한 패키지가 설치되어 있는지 확인
echo "패키지 설치 상태를 확인합니다..."
python3 -c "import mediapipe, cv2, numpy, sounddevice, PySide6; print('✅ 모든 패키지가 정상적으로 설치되어 있습니다.')" || {
    echo "❌ 일부 패키지가 누락되었습니다. requirements.txt를 다시 설치합니다..."
    pip install -r requirements.txt
}

# 프로그램 실행
echo "프로그램을 실행합니다..."
python3 scr/swtask.py





