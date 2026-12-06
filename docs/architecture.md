# 내부 구조

코드를 고치는 사람을 위한 메모. 설치·실행은 [README](../README.md)를 본다.

## 모듈 의존 관계

```
main.py ─► ui.py ─┬─► loader.py ─► audio.py, chart.py
                  ├─► stage.py  ─► audio.py (song_time), theme.py
                  ├─► vision.py ─► camera.py, overlay.py, audio.py
                  ├─► widgets.py, theme.py
                  └─► game.py, chart.py
config.py  ◄── 모든 모듈 (경로, OS 판별, config.json)
```

- `chart.py`, `game.py`는 Qt·카메라 없이 동작한다. 판정/채보 로직은 일반 스크립트로 테스트할 수 있다.
- `audio.py`도 Qt를 쓰지 않는다.
- 플랫폼 분기는 `config.IS_MAC` / `config.IS_WINDOWS`로 하고, OS별 카메라 동작은 `camera.py` 한 곳에만 둔다.

## 스레드

| 스레드 | 하는 일 |
| --- | --- |
| Qt 메인 | UI, 100ms HUD 타이머(`refresh_status`). 리듬 모드에서는 16ms `frame_timer`가 지난 노트를 MISS 처리하고 믹스를 갱신하고 화면을 다시 그린다 |
| `VideoThread` | 카메라 캡처 + MediaPipe 추론. DJ: 제스처 값을 `audio.set_gestures()`로 보내고 OpenCV 오버레이를 그린다. 리듬: 정규화 좌표와 캡처 시각을 `hands_ready` 시그널로 보낸다 |
| `LoaderThread` | WAV 디코딩, 박자 분석, 채보 생성 (세션 시작 전 한 번) |
| sounddevice 콜백 | 볼륨/속도를 읽어 믹싱, 효과음 합성, 리듬 모드 송 클럭 갱신 |

세 스레드가 공유하는 값(`audio._mix`, `audio._clock`, `audio._sfx_voices`)은 `audio.lock` 하나로 보호한다. 밖에서는 `set_mix / set_gestures / set_hands / get_mix / song_time_at / play_sfx` 함수로만 접근한다.

## 제스처 → 오디오 (DJ)

- 볼륨: 엄지–검지 거리 ÷ 손바닥 길이(손목→중지 뿌리). 0.2~1.0 비율을 0~2.0으로 매핑
- 속도: 두 엄지 사이 거리 ÷ 평균 손바닥 길이. 0.5~4.0 비율을 0.5x~2.0x로 매핑
- 평활: 카메라 프레임마다 EMA. `ALPHA_SPEED=0.1`, `ALPHA_VOLUME=0.6` (`vision.py`). 속도는 조금만 흔들려도 음정이 떨려 들려서 강하게, 볼륨은 빠르게 반응하도록 맞췄다. 바꾸면 귀로 확인할 것
- 오디오 콜백은 블록 안에서 볼륨을 선형 램프해 지퍼 노이즈를 막는다
- 손이 사라지면 볼륨은 1.0, 속도는 1.0x로 천천히 돌아간다

손 좌우 판별: 두 손이면 화면(좌우 반전된 프레임)의 x 좌표로 나누고, 한 손이면 MediaPipe handedness를 쓴다(`swap_handedness`로 뒤집기).

## 리듬 모드 타이밍

- `audio.song_time_at(t)`는 단조 시계 `t` 시점에 플레이어가 **듣고 있는** 곡 위치를 돌려준다. 오디오 콜백이 DAC 지연(`outputBufferDacTime - currentTime`)을 반영해 `_clock`을 갱신한다.
- 노트는 `audio.song_time()` 위치에 그리고, 판정은 `song_time_at(캡처 시각) - input_offset_ms`로 한다.
- `input_offset_ms`는 카메라 노출·처리 지연을 보정한다. 결과 화면은 타이밍 오차 중앙값으로 자동 보정을 제안한다.
- 재생은 곡 시간 -3초(카운트다운)에서 시작하고, 스테이지 끝 3초 전부터 페이드아웃한다. 노트는 2초 ~ (끝 - 3.5초) 사이에만 만든다 (`loader.py` 상수).
- 스테이지 길이는 `chart.snap_stage_end()`가 설정값에 가장 가까운 마디 시작(다운비트)으로 맞춘다.
- 그루브 값이 깨끗한 원곡과 로우패스한 사본의 비율을 정한다(미스하면 먹먹해짐).

## 박자 분석 (chart.py)

11.025kHz로 다운샘플 → 로그 스펙트럴 플럭스 → 자기상관으로 템포 추정(115BPM 중심 사전분포) → Ellis 동적계획법 비트 추적 → 국소 선형 회귀로 지터 제거. 저역(150Hz 이하) 플럭스로 다운비트 위상을 찾는다. 결과는 `.chart_cache/`에 `파일명_크기_수정시각.json`으로 캐시한다. 분석 로직을 바꾸면 `CACHE_VERSION`을 올린다.

## 플랫폼 차이

| | macOS | Windows |
| --- | --- | --- |
| 카메라 백엔드 | AVFoundation → CAP_ANY | DirectShow → Media Foundation → CAP_ANY |
| 자동 선택 | 내장 카메라 우선, 아이폰/아이패드 연속성 카메라 제외 (Objective-C 런타임으로 장치 이름 조회) | 0~4번을 차례로 시도 |
| `camera_index` 지정 | 그 번호만 사용 | 그 번호 먼저, 실패하면 나머지 |
| 해상도 설정 | 640×480@30 항상 설정 | 기본값이 다를 때만 설정 (set 호출마다 ~1초 걸림) |
| UI 폰트 | Apple SD Gothic Neo | 맑은 고딕 |

MediaPipe 모델은 경로가 아니라 바이트(`model_asset_buffer`)로 넘긴다. Windows에서 MediaPipe의 파일 로더가 한글 경로를 열지 못하기 때문이다.
