#!/bin/bash
# ConMusic 실행 스크립트 (macOS)
# 사용법: 터미널에서 ./run.sh
#  - .venv 가 없으면 Python 3.11 로 만들고, 빠진 패키지는 requirements.txt 로 설치한다.

set -u
cd "$(dirname "$0")" || exit 1
echo "ConMusic 프로젝트를 시작합니다..."

VENV_PY=".venv/bin/python"

# 1. 가상환경이 없으면 Python 3.11로 새로 만든다
if [ ! -x "$VENV_PY" ]; then
    PY311=""
    for cand in python3.11 python3; do
        if command -v "$cand" >/dev/null 2>&1 && \
           "$cand" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))' 2>/dev/null; then
            PY311="$cand"
            break
        fi
    done
    if [ -z "$PY311" ]; then
        echo "❌ Python 3.11을 찾을 수 없습니다. 'brew install python@3.11' 로 설치해 주세요."
        exit 1
    fi
    echo "가상환경(.venv)이 없어 $PY311 로 새로 만듭니다..."
    "$PY311" -m venv .venv || exit 1
fi

echo "Python 버전: $("$VENV_PY" --version)"

# 2. 필요한 패키지 확인, 없으면 설치
echo "패키지 설치 상태를 확인합니다..."
if ! "$VENV_PY" -c "import mediapipe, cv2, numpy, scipy, sounddevice, soundfile, PySide6" 2>/dev/null; then
    echo "일부 패키지가 없어 설치합니다. 처음 한 번은 몇 분 걸릴 수 있습니다..."
    "$VENV_PY" -m pip install -r requirements.txt || {
        echo "❌ 패키지 설치에 실패했습니다. 위 오류 메시지를 확인해 주세요."
        exit 1
    }
fi
echo "✅ 모든 패키지가 정상적으로 설치되어 있습니다."

# 3. 프로그램 실행
echo "프로그램을 실행합니다..."
exec "$VENV_PY" scr/main.py
