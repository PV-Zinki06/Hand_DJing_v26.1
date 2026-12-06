# ConMusic

웹캠으로 잡은 손동작으로 플레이하는 음악 게임. 비트세이버 스타일의 리듬 게임 모드와, 두 WAV 파일을 손으로 실시간 믹싱하는 프리 DJ 모드가 있다. **macOS와 Windows**에서 실행된다.

- [어떤 앱인가](#어떤-앱인가)
- [실행하기 — macOS](#실행하기--macos)
- [실행하기 — Windows](#실행하기--windows)
- [사용 방법](#사용-방법)
- [설정 (config.json)](#설정-configjson)
- [폴더 구조](#폴더-구조)

## 어떤 앱인가

컨트롤러 없이 카메라 앞에서 손만 움직여 노는 음악 게임이다.

### 🎵 리듬 게임 (비트세이버 스타일)

노래 한 곡을 고르면 박자를 자동으로 분석해 채보를 만든다. 박자에 맞춰 화면에 블록이 나타나고, 바깥 원이 줄어들어 블록에 닿는 순간 검지 끝으로 치면 된다.

| 노트 | 동작 |
| --- | --- |
| 파란 블록 / 빨간 블록 | 왼손 / 오른손 검지로 콕 (어려움에서는 손 색을 지켜야 함) |
| 화살표 블록 | 화살표 방향으로 슥 베기 |
| 점선으로 이어진 두 블록 | 양손으로 동시에 |

- 판정: PERFECT / GREAT / GOOD / MISS, 콤보에 따라 점수 배율 최대 3배
- 미스가 쌓이면 음악이 물속처럼 먹먹해지고, 잘 치면 다시 선명해진다 (그루브 게이지)
- 난이도: 쉬움(2박마다, 판정 넉넉, 손 올려두기 허용) / 보통 / 어려움(8분음표, 손 색 구분)
- 스테이지 길이는 설정값에 가장 가까운 마디 끝에서 끝나고, 정확도로 S~D 랭크를 매긴다
- 싱크: 플레이 중 ← → 키로 조정하고, 결과 화면에서 평균 타이밍 오차를 자동으로 보정할 수 있다

### 🎛️ 프리 DJ

두 곡을 동시에 틀어 놓고 손으로 믹싱한다. 제한 시간 동안 화면에 나오는 미션 자세를 잠깐 유지하면 성공이다.

| 입력 | 매핑 |
| --- | --- |
| 왼손 엄지–검지 거리 | 1번 트랙 볼륨 (0 ~ 2.0) |
| 오른손 엄지–검지 거리 | 2번 트랙 볼륨 (0 ~ 2.0) |
| 양손 사이 거리 | 재생 속도 (0.5x ~ 2.0x) |

볼륨은 손바닥 크기에 대한 비율로 계산해서 손 크기나 카메라와의 거리에 덜 민감하다. 한 손만 보이면 그 손의 볼륨만 바뀌고 속도는 1.0x로 천천히 돌아간다. 두 곡의 샘플레이트가 달라도 자동으로 맞춘다.

## 공통 요구 사항

- **Python 3.11** (실행 스크립트가 3.11을 찾는다. 3.13 이상은 mediapipe 0.10.21이 지원하지 않는다)
- 웹캠
- 스피커/이어폰 (리듬 모드는 블루투스 이어폰보다 유선이 싱크가 잘 맞는다)
- 처음 실행 시 패키지를 내려받기 위한 인터넷 연결 (PySide6, mediapipe 등이 커서 몇 분 걸린다)

`music/` 폴더에 들어 있는 WAV 파일이 곡 목록에 나온다. 파일명이 `가수 - 제목.wav` 형식인 파일이 하나라도 있으면 그 형식의 파일만 보여준다.

---

## 실행하기 — macOS

macOS 12(Monterey) 이상, Apple Silicon / Intel 모두 가능.

### 1. Python 3.11 설치 (처음 한 번)

```bash
brew install python@3.11
```

Homebrew가 없으면 [python.org](https://www.python.org/downloads/macos/)에서 3.11 설치 파일을 받아도 된다.

### 2. 실행

프로젝트 폴더에서:

```bash
./run.sh
```

`run.sh`는 다음을 자동으로 한다.

1. `.venv/`가 없으면 Python 3.11로 가상환경을 만든다
2. 필요한 패키지가 없으면 `requirements.txt`로 설치한다 (처음 한 번은 몇 분 걸림)
3. `scr/main.py`를 실행한다

<details>
<summary>스크립트 없이 직접 실행하기</summary>

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python scr/main.py
```

</details>

### 3. 카메라 권한

처음 실행하면 macOS가 카메라 권한을 묻는다. 권한은 **앱을 실행한 터미널(또는 VS Code 등 IDE)** 에 주어진다.

### macOS에서 잘 안 될 때

| 증상 | 해결 |
| --- | --- |
| "카메라 준비 중..."에서 멈춤 | 시스템 설정 → 개인정보 보호 및 보안 → 카메라에서 터미널/IDE 권한을 켜고 앱을 다시 실행 |
| 아이폰 카메라(연속성 카메라)가 잡힘 | `config.json`에서 `camera_index` 줄을 지우면 내장 카메라를 자동으로 고른다. 터미널 로그의 "감지된 카메라 목록"을 보고 번호를 직접 지정해도 된다 |
| `./run.sh: Permission denied` | `chmod +x run.sh` |
| `Python 3.11을 찾을 수 없습니다` | `brew install python@3.11` 후 다시 실행 |
| 오디오 오류 창이 뜸 | 시스템 설정 → 사운드에서 출력 장치를 확인. 블루투스 기기를 막 연결/해제했다면 앱을 다시 시작 |

---

## 실행하기 — Windows

Windows 10 / 11 (64비트).

### 1. Python 3.11 설치 (처음 한 번)

[python.org](https://www.python.org/downloads/windows/)에서 **Python 3.11.x Windows installer (64-bit)** 를 받아 설치한다. 설치 화면에서 **"py launcher"** 가 체크되어 있어야 한다(기본값).

설치 확인 (PowerShell 또는 명령 프롬프트):

```powershell
py -3.11 --version
```

### 2. 실행

프로젝트 폴더에서 **`run.bat`을 더블클릭**한다. 또는 PowerShell에서:

```powershell
.\run.ps1
```

`run.bat`은 실행 정책 제한을 우회해 `run.ps1`을 부르고, `run.ps1`은 다음을 자동으로 한다.

1. `.venv\`가 없으면 `py -3.11`로 가상환경을 만든다
2. 필요한 패키지가 없으면 `requirements.txt`로 설치한다 (처음 한 번은 몇 분 걸림)
3. `scr\main.py`를 실행한다

오류가 나면 창이 바로 닫히지 않고 멈춰 있으니 메시지를 확인할 수 있다.

<details>
<summary>스크립트 없이 직접 실행하기</summary>

```powershell
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python scr\main.py
```

PowerShell에서 `activate`가 막히면 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`를 한 번 실행하거나, 활성화 없이 `.venv\Scripts\python.exe scr\main.py`로 실행한다.

</details>

### 3. 카메라 권한

설정 → 개인 정보 및 보안 → 카메라에서 **"카메라 액세스"** 와 **"데스크톱 앱이 카메라에 액세스하도록 허용"** 이 둘 다 켜져 있어야 한다.

### Windows에서 잘 안 될 때

| 증상 | 해결 |
| --- | --- |
| "카메라 준비 중..."에서 멈춤 | 위의 카메라 권한 확인. Zoom/Teams/카메라 앱 등 카메라를 쓰는 프로그램을 모두 닫기 |
| 외장 웹캠 대신 노트북 카메라가 잡힘 | `config.json`의 `camera_index`를 `1`, `2` … 로 바꿔 본다. 지정한 번호가 안 열리면 나머지 번호를 차례로 시도한다 |
| 카메라가 늦게 켜짐 | Windows는 DirectShow → Media Foundation 순으로 카메라를 열어 본다. 처음 몇 초는 정상 |
| `Python 3.11을 찾을 수 없습니다` | python.org에서 3.11을 설치하고 `py -3.11 --version`이 되는지 확인 |
| 오디오 오류 창이 뜸 | 소리 설정에서 기본 출력 장치를 확인. 앱은 장치의 기본 샘플레이트로 자동 재시도한다 |
| 경로에 한글이 있어도 되나? | 된다. 손 인식 모델은 파일 경로가 아니라 바이트로 읽어서 한글 경로 문제를 피한다 |

---

## 사용 방법

1. 위쪽에서 **리듬 게임** 또는 **프리 DJ**를 고른다. 리듬 게임은 난이도도 고른다.
2. 곡 카드를 누른다 — 리듬 게임은 1곡, 프리 DJ는 2곡(먼저 고른 곡이 CH 1). **랜덤 뽑기**도 된다.
3. **게임 시작!** 을 누르면 곡을 분석한 뒤(처음 한 번만 1~2초, 이후 `.chart_cache/`에 캐시) 창이 최대화되며 시작한다.
4. 카메라에 양손이 보이도록 선다. 리듬 게임은 3초 카운트다운 뒤 시작한다.
5. 스테이지가 끝나면 결과 화면이 나온다. **한 번 더!** 는 같은 곡/난이도로 다시, **메인 메뉴로** 는 곡 선택으로.

| 키 | 동작 |
| --- | --- |
| `ESC` | 스테이지 중단 |
| `←` / `→` | (리듬) 판정 싱크를 10ms씩 조정. 판정이 늦게 느껴지면 →, 이르면 ← |

## 설정 (config.json)

프로젝트 루트의 `config.json`. 모든 키는 선택이고, 없으면 기본값을 쓴다.

| 키 | 기본값 | 설명 |
| --- | --- | --- |
| `camera_index` | 자동 | 사용할 카메라 번호. macOS는 지정한 번호만 쓰고, Windows는 지정한 번호를 먼저 시도한 뒤 다른 번호로 넘어간다 |
| `rhythm_stage_seconds` | 90 | 리듬 스테이지 길이(초). 가장 가까운 마디 끝으로 맞춰진다. `0`이면 노래 전체 |
| `dj_stage_seconds` | 90 | 프리 DJ 스테이지 길이(초) |
| `input_offset_ms` | 0 | 리듬 판정 싱크 보정값. ← → 키나 결과 화면의 자동 보정이 저장한다 |
| `swap_handedness` | false | 한 손만 보일 때 좌우가 반대로 잡히면 `true` |

예시:

```json
{
  "rhythm_stage_seconds": 40,
  "dj_stage_seconds": 40
}
```

## 폴더 구조

```
run.sh                macOS 실행 스크립트
run.bat / run.ps1     Windows 실행 스크립트 (run.bat 더블클릭)
requirements.txt      Python 패키지 목록 (macOS / Windows 공통)
config.json           사용자 설정
scr/
  main.py             진입점
  config.py           경로, OS 판별, config.json 읽기/쓰기
  audio.py            WAV 로딩, DJ/리듬 오디오 스트림, 송 클럭, 효과음
  camera.py           OS별 카메라 찾기/열기 (AVFoundation / DirectShow·MSMF)
  vision.py           카메라 + MediaPipe 손 인식 스레드, DJ 제스처 매핑
  overlay.py          DJ 모드 네온 오버레이 (OpenCV)
  chart.py            박자 분석 + 채보 생성 (Qt 없음)
  game.py             리듬 판정, DJ 미션 (Qt 없음)
  loader.py           곡 로딩/분석 백그라운드 스레드
  theme.py            색상, 폰트, 스타일시트
  widgets.py          원형 게이지, 곡 카드
  stage.py            카메라 화면 + 노트/이펙트 그리기
  ui.py               메인 창 (곡 선택 → 플레이 → 결과)
  hand_landmarker.task  MediaPipe 손 인식 모델 (scr/ 안에 그대로 둘 것)
music/                샘플 WAV
assets/               배경 이미지
docs/architecture.md  내부 구조 메모 (스레드, 타이밍, 오디오)
```

## 무엇으로 만들었나

PySide6로 GUI를, MediaPipe HandLandmarker로 손 인식을, sounddevice로 오디오 출력을 담당한다. 박자 분석은 numpy/scipy만으로 직접 구현했다(스펙트럴 플럭스 → 템포 추정 → 동적계획법 비트 추적). 캡처/추론, 오디오 콜백, UI가 각각 다른 스레드에서 돈다. 자세한 내부 구조는 [docs/architecture.md](docs/architecture.md)에 있다.
