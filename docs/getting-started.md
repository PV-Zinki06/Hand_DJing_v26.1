# 시작하기

ConMusic을 처음 띄울 때 필요한 환경, 설치, 실행, 사용 흐름을 모은 문서.

[← 메인으로 돌아가기](../README.md)

## 요구 사항

- macOS (카메라 백엔드로 AVFoundation을 사용)
- Python 3.11
- 웹캠, 그리고 터미널/IDE에 카메라 권한
- 샘플레이트가 같은 WAV 파일 두 개

## 설치

저장소를 받은 뒤 가상환경을 만들고 의존성을 설치한다.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

저장소에 이미 `.venv/`가 들어있는 경우 위 단계는 건너뛰어도 된다.

## 실행

가장 간단한 방법은 다음 스크립트를 쓰는 것이다.

```bash
./run_app.sh
```

직접 띄우려면

```bash
source .venv/bin/activate
python scr/swtask.py
```

`./run.sh`도 있지만 이쪽은 `venv/` 디렉터리를 기준으로 동작하고 빠진 의존성을 자동으로 설치한다. 환경에 맞는 스크립트를 골라 쓰면 된다.

## 사용 흐름

1. `Select File 1`, `Select File 2`로 WAV 두 개를 고른다. 샘플레이트가 다르면 `Start` 버튼이 활성화되지 않는다.
2. `Start`를 누르면 모니터 화면으로 넘어간다.
3. 카메라에 두 손을 보여주면 인식된 거리에 따라 좌/우 볼륨과 속도 게이지가 움직인다.
4. `Stop` 또는 창을 닫으면 오디오와 캡처 스레드가 정리된다.

## 잘 안 될 때

- **카메라가 잡히지 않음**: 시스템 설정 → 개인정보 보호 및 보안 → 카메라에서 터미널/IDE의 권한을 켠다.
- **아이폰 연속성 카메라가 잡힘**: macOS 제어 센터에서 비디오 효과를 열고 내장 카메라로 바꾼다.
- **샘플레이트 오류**: 두 WAV 파일의 샘플레이트가 같은지 확인한다. 변환 기능은 들어있지 않다.
- **인식이 끊김**: 손이 프레임 밖으로 나갔거나 조명이 부족할 때 발생한다. 두 손이 모두 화면에 보이도록 한다.

## 폴더 구조

```
scr/
  swtask.py             앱 진입점, QApplication 부트스트랩
  core.py               오디오 파이프라인 + MediaPipe 추론을 도는 VideoThread
  ui.py                 PySide6 위젯 (파일 선택 페이지, 모니터 페이지, 게이지)
  hand_landmarker.task  MediaPipe HandLandmarker 모델
music/                  테스트용 샘플 WAV
assets/                 UI 리소스
docs/                   사용 문서
```

## 내부 동작 메모

세 개의 스레드가 동시에 돈다.

- Qt 메인 스레드: UI 이벤트 루프, 400ms 주기로 게이지 갱신
- `VideoThread`: 카메라 캡처와 손 추론, 프레임마다 `QImage` 시그널 방출
- sounddevice 콜백 스레드: 공유 변수에서 볼륨/속도를 읽어 믹싱과 리샘플링

공유 변수(`current_speed1/2`, `current_volume1/2`)는 [scr/core.py](../scr/core.py)의 `threading.Lock`으로 보호한다. 제스처와 오디오 사이 동작을 바꿀 때는 이 락과 평활 상수(`alpha_speed=0.1`, `alpha_volume=0.6`)를 같이 봐야 한다.

## 알려진 한계

- macOS 전용. `cv2.CAP_AVFOUNDATION`과 카메라 인덱스 처리가 macOS 동작에 맞춰져 있다.
- 두 입력 파일의 샘플레이트가 일치해야 한다.
- 한 손만 인식되는 동안에는 그 손에 해당하는 채널만 반응하고, 속도는 직전 값에 머문다.
