# ConMusic - 손 제스처 오디오 컨트롤러

손 제스처를 사용하여 두 개의 오디오 파일을 동시에 제어할 수 있는 프로그램입니다.

## 🎯 기능

- **손 제스처 인식**: MediaPipe를 사용한 실시간 손 랜드마크 검출
- **오디오 믹싱**: 두 개의 WAV 파일 동시 재생 및 실시간 제어
- **볼륨 제어**: 왼손/오른손 엄지-검지 거리로 각각의 오디오 볼륨 조절
- **속도 제어**: 양손 사이의 거리로 재생 속도 조절
- **실시간 비주얼 피드백**: 카메라 화면에 제스처 인식 결과 표시

## 🛠 환경 설정

### 필요 조건
- Python 3.11
- 웹캠 (맥북 내장 카메라)
- WAV 오디오 파일 2개

### 설치 및 실행

1. **간단한 실행** (권장):
   ```bash
   ./run.sh
   ```

2. **수동 실행**:
   ```bash
   source venv/bin/activate
   python3 scr/swtask.py
   ```

## 🎮 사용법

1. **파일 선택**:
   - "Select File 1" 버튼으로 첫 번째 WAV 파일 선택
   - "Select File 2" 버튼으로 두 번째 WAV 파일 선택
   - "Start" 버튼 클릭

2. **손 제스처 제어**:
   - **왼손**: 엄지와 검지 거리로 첫 번째 오디오 볼륨 조절
   - **오른손**: 엄지와 검지 거리로 두 번째 오디오 볼륨 조절
   - **양손 거리**: 재생 속도 조절 (가까이 = 느리게, 멀리 = 빠르게)

3. **종료**:
   - "Stop" 버튼 클릭 또는 창 닫기

## 📁 프로젝트 구조

```
ConMusic/
├── scr/
│   ├── swtask.py              # 메인 프로그램
│   └── hand_landmarker.task   # MediaPipe 손 인식 모델
├── venv/                      # Python 가상환경
├── requirements.txt           # 패키지 의존성
├── run.sh                     # 실행 스크립트
└── README.md                  # 프로젝트 설명
```

## 🔧 기술 스택

- **GUI**: PySide6 (Qt)
- **컴퓨터 비전**: OpenCV, MediaPipe
- **오디오 처리**: SoundDevice, SciPy
- **수치 계산**: NumPy

## ⚠️ 주의사항

- 손이 카메라에 잘 보이도록 충분한 조명 확보
- 두 손 모두 인식되어야 제어 가능
- 아이폰 원격 카메라 연결 시 맥북 내장 카메라로 전환 필요

## 🐛 문제 해결

### 카메라 문제
- 아이폰 연결 해제: Control Center → Video Effects → Built-in Camera 선택
- 카메라 권한 확인: System Settings → Privacy & Security → Camera

### 오디오 문제
- WAV 파일 샘플레이트가 동일한지 확인
- 오디오 출력 장치 설정 확인





