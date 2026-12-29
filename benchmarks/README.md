[0.42.0 video playback and parity measurements](VIDEO.md)

# v0.30.0 성능 실험

기준 태그는 `v0.30.0` (`ea30a63`)이다. 두 실험 브랜치는 기존 UI, API 필드, 카메라 좌표, 프레임 번호, JPEG 설정, 모델과 배치 크기, 검사 규칙, 캐시 키를 유지한다. 패키지 버전은 그대로여서 실험 결과를 식별할 때는 Git 커밋을 사용한다.

## 두 브랜치에서 공유하는 변경

- PyAV가 같은 스트림을 다시 탐색할 때 컨테이너를 재사용한다. 100만 화소 이상 H.264와 MPEG-4 영상은 디코더당 5개 프레임 스레드를 쓴다. 초반 프레임은 처음부터 열며 기존 PTS 대조와 실패 시 순차 판독 경로를 유지한다. 고해상도 다중 영상은 추가 디코더 버퍼와 CPU를 쓴다.
- 미리보기는 가로세로 비율이 정확하게 유지되고 정수 행에서 나눌 수 있는 RGB 영상에 한해 Pillow bicubic을 최대 6개 작업으로 분할한다. 각 작업은 원본 전체에서 샘플링한다. 나머지는 기존 thumbnail 경로를 쓴다.
- 해상도는 파일 상태별로 최대 64개 재사용한다. 뷰어는 메모리의 동일한 에피소드 객체에 한해 숫자 배열과 메시 응답을 각각 최대 16 MiB, 한 건씩 기억한다. 형상은 URDF 및 참조 파일의 상태도 대조한다. 보정, 손, 검사와 작업 상태는 요청마다 재평가한다. JSON 공백 및 최상위 필드 순서가 바뀔 수 있다.
- 디스크에 넘긴 RGB는 검증, 캐시 키 계산과 OpenCV 전송 시 바이트로 읽는다. GPU 추론은 2개 이상 배치, 배치당 최대 8장, RGB 원본의 4바이트 픽셀 환산 최대 64 MiB인 경우 한 배치만 앞서 CPU 전처리한다. GPU 호출, OOM 분할 및 출력 순서는 유지한다. 추가 메모리에는 전처리 텐서도 포함된다.

## 비교 재현

세 checkout에서 동일한 CPython 3.12 환경을 쓴다. dev 및 models 의존성, Playwright Chromium, 로컬 모델 3종, RobotOps의 실제 데이터 경로가 필요하다. 벤치마크는 임시 상태와 결과 캐시를 사용하며 모델을 내려받지 않는다. 데이터가 없는 곳에서는 해당 ID의 비교를 재현할 수 없다.

```sh
# 비교 스크립트는 실험 checkout에서 가져와 기준 태그에도 똑같이 적용한다.
script="$PWD/benchmarks/compare.py"
python "$script" /tmp/robotops-one.json --suite http
```

`--suite browser`는 Chromium에서 프레임 변경을 측정한다. `--suite inference`는 MPS가 필요하다. 옵션을 생략하면 세 묶음을 차례로 실행한다. Rust를 빌드한 checkout에서는 `--native`를 붙인다. 각 폴더에서 같은 스크립트를 호출하고 결과 파일 이름을 달리한다. 기본 확인문이 켜진 Python으로 실행한다.

- HTTP는 로컬 서버를 새로 띄워 상태 코드와 응답 본문 수신까지 측정한다. JSON 파싱 및 대조는 측정에서 제외한다. first는 해당 프로세스에서 시연별 첫 요청이다. 디스크 캐시는 비우지 않는다. repeat는 같은 시연의 연속 요청이며 rebuild는 G1과 Panda를 번갈아 열어 마지막 인코딩을 교체한다. 최초 교대 때는 입력 준비 비용이 포함될 수 있다.
- 연속 이동은 첫 8회를 제외한 40회, 재요청은 같은 행을 반복한다. 임의 탐색은 64번째 행 이후 고정 시드 87의 중복 없는 24곳이다. 브라우저에서는 setFrame부터 모든 카메라의 이미지가 교체되고 오버레이가 갱신되어 data-frame이 바뀔 때까지 잰다. 모니터에 표시될 때까지의 지연과는 차이가 있다.
- 추론은 EgoDex 16장, 배치 4 구성이다. 모델별 첫 실행을 제외한 3회에 대해 새로운 캐시로 Hub.run 전체를 측정하고 곧바로 같은 입력을 반복한다. 모델 초기화, FrameStore 생성, 별도 입력 검증은 해당 시간에서 제외한다.
- 결과의 sha256 객체는 정렬 후 JSON, JPEG 원본 바이트, 입력 검증값, 모델별 캐시 키 및 출력 바이트의 해시다. 비교 대상의 키 집합과 해시를 모두 대조한다. 새로운 의존성이나 장치로 재측정하면 결과가 달라질 수 있다.

## 하이브리드 빌드

이 브랜치는 소스 checkout에서 선택적으로 PyO3 확장을 로드한다. Rust stable 및 시스템 링커를 설치하고 RobotOps와 같은 Python으로 아래 명령을 실행한다. 최초 빌드에는 Cargo 의존성 다운로드가 필요하다.

```sh
python native/build.py
python -c 'from robotops.wire import numeric; assert numeric is not None; print(numeric.__module__)'
python -m pytest -q
(cd native && cargo test --locked && cargo clippy --locked --all-targets -- -D warnings)
python benchmarks/compare.py /tmp/robotops-native.json --native
```

스크립트가 현재 CPython용 공유 라이브러리를 robotops 폴더에 배치한다. Rust 소스나 Python 환경이 달라지면 다시 빌드한다. 컴파일된 라이브러리는 Git과 범용 Python wheel에 포함되지 않는다. 확장이 없으면 Python 구현을 쓴다. 하이브리드 측정은 확장 로드를 확인한 뒤 진행한다.

숫자 정밀도 처리는 기존 NumPy에서 수행한다. Rust는 원소 128개 이상인 1·2차원 float64 신호, 궤적, 관절값과 링크 행렬을 네이티브 바이트 순서로 전달받아 GIL을 놓고 JSON 숫자로 만든다. 길이와 행 너비를 확인하며 NaN과 무한대는 기존과 같이 null로 보낸다. 숫자의 지수 표기법이 달라질 수 있어 JSON은 파싱한 값으로 비교한다. GPU 연산과 영상 코덱은 두 실험 브랜치에서 같다.

### 세 버전 일괄 실행

브랜치 세 개를 서로 다른 경로에 체크아웃하고 하이브리드 확장을 먼저 빌드한다. 실험 checkout의 루트에서 아래 예시처럼 실행한다. 마지막 인자는 새로 생성할 결과 디렉터리다. 실행 중에 테스트를 돌리거나 다른 무거운 프로세스를 실행하면 측정에 영향을 줄 수 있다.

```sh
python benchmarks/run_matrix.py ../robotops ../robotops-python ../robotops-hybrid /tmp/robotops-comparison
```

실행 순서는 기준·Python·하이브리드, 하이브리드·기준·Python, Python·하이브리드·기준이다. 각 실행은 별도 Python 프로세스를 쓴다. 스크립트는 실행별 커밋과 원시 지연 시간, 모델 출력 및 응답의 해시, 백분위수 CSV와 시연별 기본 검사 해시를 기록한다. 전체 9회에 대해 대조하며 불일치를 발견하면 실패한다. 중앙값과 P95는 같은 빌드의 측정값을 합친 뒤 계산한다. 첫 요청은 표본 3개이므로 중앙값만 기록한다.

### 뷰어 메모리

지연 시간 측정이 끝난 후 각 checkout에서 같은 스크립트를 따로 실행한다. 아래 경로는 예시다. 파일명은 버전별로 구분한다.

```sh
python ../robotops-python/benchmarks/memory.py /tmp/rss-base.json
```

새 서버에 Mobile UMI의 카메라 4대, 연속 24행과 임의 12행을 요청한다. 약 10ms마다 서버 프로세스의 RSS를 MiB로 샘플링한다. 이 최댓값은 운영체제가 기록한 정확한 고수위 값과 다를 수 있다. 응답 JPEG 묶음의 해시도 저장한다.
