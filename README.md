# RobotOps 0.6.2

로봇 시연을 검토하고 같은 실험을 다시 실행하기 위한 로컬 Python 도구다. 원본 데이터의 형식을 유지하고 읽을 때만 공통 인터페이스를 적용한다.

## 데이터 없이 둘러보기

Mac에서 **Try RobotOps.command**를 열거나 터미널에서 `./robotctl demo`를 실행한다. 원판을 옮기는 4초짜리 합성 시연이 열린다. 상단에서 **검토 목록**을 누르면 추적 신뢰도를 일부러 낮춘 57~59행을 찾을 수 있다. 59행을 누르고 재생해 마지막 119행까지 확인한다. 데모는 메모리 안에서 생성하며 기존 자료, 등록 정보와 실험을 읽거나 변경하지 않는다. 사용자 자료로 돌아가려면 데모 서버를 종료하고 `./robotctl view`를 실행한다.

## 새 환경에서 설치 검증

```bash
./robotctl selftest
./robotctl selftest --models
```

첫 명령은 기본 패키지와 CPU만으로 실행된다. 임시 폴더에 합성 시연 7행을 등록하고 의도한 저신뢰도 구간을 확인한다. 수치 채널·시간축 내보내기와 다시 읽기, 계획 검사, 두 번의 큐 실행, 결과 해시와 검사 전후 비교, 미리보기 복원, 광류·추적·분할 캐시 재사용까지 시험한다. 원래 등록 정보와 실행 중인 작업은 건드리지 않는다. 끝나면 임시 폴더를 정리한다. JSON에 ok와 완료한 checks가 표시된다. 실패하면 종료 코드 2와 실패 단계 및 오류 메시지를 확인한다.

두 번째 명령은 로컬 가중치가 있는 경우에만 쓴다. 세 신경망 모델을 추가하고 모델별 실제 장치를 표시한다. 소스판은 필요한 Python 패키지를 설치할 수 있다. 두 검사 모두 모델 가중치는 내려받지 않는다. 이 결과만으로 실제 사용자의 데이터 경로와 하드웨어까지 정상인지 알 수 없으므로 doctor도 함께 실행한다.

## 시작하기

1. 먼저 `./robotctl doctor --gpu`로 데이터 경로, 사용 가능한 로컬 모델 파일, 여유 공간과 추론 장치를 확인한다. 모델 파일이 있다는 표시만으로 추론 성공을 보장하지 않는다.
2. `./robotctl view`로 뷰어를 열고 상단에서 **검토 목록**을 누른다. 기본 검사와 전체 디코딩 중 하나를 선택하고 경고 행의 프레임 번호를 누르면 원래 시연으로 이동한다. 저장된 보고서를 읽으므로 데이터가 바뀌었을 때는 새 검사가 필요하다.
3. **비슷한 장면**은 현재 위치에 가장 가까운 색인 프레임을 기준으로 다른 시연 최대 8개를 찾는다. 기준 프레임이 표시된다. **실험 기록**의 추론 버튼을 누르면 해당 실험의 첫 입력 프레임이 열린다. 주소의 # 뒤에 시연 ID, 프레임과 카메라가 저장되므로 같은 서버에서 새로고침해도 위치를 유지한다.
4. `./robotctl plan examples/night.yaml`에서 작업 범위와 카메라, 모델 리비전을 먼저 확인한다. 실제 검증과 추론은 submit으로 실행한다. 모델 로딩, 입력의 모든 행 디코딩 또는 사용자 command 실행은 plan에서 수행하지 않는다.

이 Mac의 실행 파일은 인접한 outputs 폴더의 Validation, Deep, Search를 읽는다. 새 설치에서는 ROBOTOPS_REPORTS에 위 세 폴더를 담을 상위 디렉터리를 지정할 수 있다. 예를 들어 다음과 같이 별도의 검증 결과를 만든다.

```bash
export ROBOTOPS_REPORTS="$PWD/my-reports"
./robotctl audit "$ROBOTOPS_REPORTS/Validation" --ids cup-252 cup-39
./robotctl index "$ROBOTOPS_REPORTS/Search" --samples 3
./robotctl view
```

## Mac에서 바로 열기

**Open RobotOps.command**를 더블클릭한다. 열린 터미널을 종료하면 뷰어도 끝난다. 웹 서버는 127.0.0.1의 빈 포트를 쓴다. 원본 경로와 캐시는 로컬에 유지한다.

1. UMI 컵 252번에서 **다음 이상 구간**을 누른다. 프레임 77, 92, 361, 367, 368에서 직전 구간의 Panda 관절 평균 속도가 한도를 넘는다. 신호의 첫 행은 표시용 0이다. 원래 UMI가 기록한 관절값으로 오해하지 않도록 주의한다. 이 관절 궤적은 기존 Panda IK의 결과다.
2. Mobile UMI를 선택해 네 영상을 나란히 본다. 촬영 시각과 명목 시각의 차이는 clock_delta_ms로 본다. 시연의 같은 행에 있는 영상끼리 표시하며 장치 간 시각 오차는 보정하지 않는다.
3. G1의 0번과 81번은 관절 이름으로 매핑한 29축을 골반 기준으로 표시한다. 이동 경로와 Dex3 손가락은 재구성하지 않는다. 그리드는 시각화 보조선이다.
4. EgoDex의 256번은 좌우 손 신뢰도를 각각 확인한다. SubtaskBench에는 라벨 경계가 파란색으로 보인다. 신호 그래프를 클릭하면 프레임을 이동하고 드래그와 휠로 3D 시점을 조절한다.

뷰어는 최대 여섯 개의 영상 디코더를 유지한다. 가까운 다음 행은 열린 디코더에서 이어 읽고 표시 시각이 맞는지 확인한다. 뒤로 이동하거나 먼 행을 고르면 다시 탐색한다. 큰 파일의 재생은 시간에 맞춰 화면 갱신을 건너뛸 수 있다. 같은 행의 모든 카메라가 준비되면 영상을 함께 갱신한다. 읽지 못한 카메라는 해당 행에서 비워 두고 오류를 표시한다. 불러오는 중에는 시각과 신호가 영상보다 앞설 수 있으므로 카메라 왼쪽 위에 표시된 행 번호를 확인한다. 정밀 비교 시 일시정지 후 해당 번호를 확인한다. 영상 파일의 임의 탐색은 패킷의 표시 시각을 정렬해 행 번호를 매핑한다. 처음 멀리 이동하면 파일을 한 번 훑으므로 시간이 걸릴 수 있다. 시각이 중복되거나 색인을 만들 수 없으면 처음부터 순서대로 디코딩한다. MP4에 별도 timestamp가 있으면 그 시각을 우선한다. 단독으로 등록한 로컬 MP4와 SubtaskBench 중 프레임률 추정치가 서로 다른 파일은 사용 가능한 표시 시각을 첫 프레임 기준 초 단위로 변환해 재생 및 레이블에 적용한다. 이때 화면의 clock은 presentation이다. 촬영 원시각과 구분해야 한다. 타임스탬프 색인을 만들 수 없거나 대량 검사에서 프레임률 추정치가 일치하면 평균 FPS 기반 nominal을 사용한다. 이 추정치는 가변 FPS 영상에서 실제 시각과 다를 수 있다.

**Check Overnight.command**를 열면 인접한 Deep 폴더의 전체 검사 진행률을 표시한다. 같은 폴더를 검사 중인 RobotOps 프로세스가 있으면 그대로 관찰하고, 중단되어 있고 미완료일 때만 저장된 결과를 재사용해 한 번 재개한다. 소스만 이동한 경우 먼저 필요한 데이터가 있는지 확인한다.

## CLI

소스 ZIP을 푼 macOS·Linux 환경은 uv가 필요하다. `./robotctl demo` 또는 `./robotctl view`를 처음 실행하면 잠금 파일로 .venv에 기본 패키지를 설치한다. 처음 설치할 때 로컬 패키지 캐시가 없으면 네트워크가 필요하다. gpu, index, plan, submit, worker, resume, retry, mcp를 처음 실행하면 models 의존성을 추가한다. 모델 가중치는 자동으로 받지 않는다. `ROBOTOPS_MODELS=0`은 추가 설치를 생략하고 `ROBOTOPS_MODELS=1`은 models까지 설치한다. 이미 설치한 패키지를 지우지 않는다. `doctor --gpu`에서 torch를 찾을 수 없으면 `./robotctl gpu`로 환경부터 준비한다.

아래 예시는 이 폴더 기준이다. Mac에서는 동봉한 실행 파일을 쓴다. 다른 컴퓨터에서는 Python 3.12와 uv로 설치하고 robotctl을 사용한다. 실행 파일이 이동하면 uv로 새 환경을 만든다. 데이터와 가중치는 소스 배포본에 들어 있지 않다.

```bash
./robotctl catalog --family G1
./robotctl check cup-252 --deep
./robotctl issues --id cup-252
./robotctl issues --deep --limit 10 --offset 0
./robotctl similar cup-252 --frame 92 --limit 5
./robotctl audit ./audit-run --ids cup-252 mobile-0 g1-0
./robotctl export cup-252 ./cup-signals
./robotctl add copied ./cup-signals/signals.npz
./robotctl check copied
./robotctl gpu
./robotctl models
./robotctl submit examples/night.yaml
./robotctl status
```

```bash
uv sync --frozen --all-extras
uv run --all-extras pytest -q
uv run --all-extras ruff check robotops tests
uv run --all-extras robotctl view
```

**저장 위치**　이 Mac에서 동봉한 실행 파일은 프로젝트의 work/state에 작업, 입력 설정 복사본, 소스 복사본, 로그와 추론 캐시를 둔다. 이동 설치 또는 Python 패키지의 기본값은 ~/.local/share/robotops다. ROBOTOPS_HOME으로 위치를 고정할 수 있다. 패키지는 macOS와 Linux용이다. Windows에서는 fcntl과 프로세스 그룹에 맞는 별도 실행기가 필요하다.

## 등록 정보 관리

`sources`는 사용자가 직접 등록한 데이터의 접근 상태를 출력한다. 한 파일이 이동해도 접근 가능한 다른 데이터는 계속 쓸 수 있다. `relocate NAME NEW_PATH`로 등록 경로를 고치고 `remove NAME`으로 등록만 해제한다. 새로 등록한 일반 폴더는 최초 파일의 이름과 ID를 고정한다. 이후 추가된 파일의 ID는 이름 기준으로 생성해 목록 순서가 달라져도 기존 시연을 가리킨다. 원래 이름으로 파일 내용을 교체한 경우에는 같은 ID가 유지된다. 0.1에서 등록한 일반 폴더에는 고정 기록이 없어 파일명 기반 ID를 사용하므로 catalog에서 변경된 ID를 확인한다. CLI 오류의 원문이 필요하면 ROBOTOPS_DEBUG=1을 사용한다.

## 입력 추가와 내보내기

```bash
./robotctl add sample /absolute/path/to/dataset
./robotctl catalog --family Local
./robotctl view
```

- 자동 검색은 ~/workspace/umi, ~/workspace/human_ego 및 ~/Dataset/SubtaskBench의 기존 로컬 배치를 따른다. ROBOTOPS_WORKSPACE와 ROBOTOPS_BENCH로 변경할 수 있다. 추가한 경로는 sources.json에 기록한다.
- `./robotctl sources`와 `doctor`는 LeRobot의 로컬 시연 수(episodes)와 메타데이터의 전체 수(declared)를 표시한다. 일부만 있으면 partial로 표시하고 로컬 시연만 검사한다. 이 Mac의 G1은 전체 118편 중 2편을 보유하고 있다. 선언된 카메라의 영상 메타데이터가 빠지거나 영상 시작 행이 음수이면 실패한다.
- LeRobot v2의 chunk별 episode 파일, v3의 meta/episodes 및 공유 Parquet와 영상 파일에서 에피소드를 찾는다. 경로와 열 이름이 다른 배포본에는 어댑터가 필요하다. 여러 에피소드가 섞인 파일은 LeRobot 루트로 등록한다. 파일 하나만 등록하면 하나의 시연으로 읽는다.
- 일반 NPZ, HDF5, Zarr v2 그룹은 시간축이 첫 번째인 숫자 배열을 읽는다. RGB는 N×H×W×3이다. Parquet의 숫자 열과 같은 이름의 MP4도 읽는다. 자동 추론이 어려운 메타데이터, 사용자 정의 코덱 및 중첩 스키마는 맞춤 어댑터에서 처리한다. 신뢰할 수 있는 로컬 파일만 등록한다.
- MP4 옆에 같은 이름의 JSON을 두면 아래 형식으로 초 단위 timestamp, 프레임별 signals와 밀리초 단위 segments를 가져온다. 시간축이 없는 DexUMI 등의 행 번호는 초로 변환하지 않는다.
- export는 파생 숫자 배열과 메타데이터를 NPZ와 JSON으로 내보낸다. 0.2부터 signals.npz와 metadata.json을 같은 폴더에 보관한 뒤 signals.npz를 등록하면 원래 시간축과 시각의 출처, 채널명, 자료형, 구간 레이블이 복원된다. JSON이 누락되거나 바뀌면 다시 열 때 오류가 표시된다. JSON에는 원본의 로컬 경로가 담긴다. 영상과 로봇 모델은 복사하지 않으므로 이 파일만으로 카메라 및 로봇 검사를 재현할 수 없다. 센서와 명령의 의미를 변환하거나 학습용 LeRobot 릴리스를 만들지는 않는다.
- fetch는 HTTPS URL, 검증할 SHA-256과 출력 경로를 받아 일치할 때만 저장한다. 리디렉션은 HTTPS 주소만 최대 5회까지 따라가며, 일치하지 않는 파일은 설치하지 않는다. URL에 계정이나 암호를 넣을 수 없다. 원격 데이터셋 검색이나 약관 승인을 자동화하지 않는다.

```json
{"timestamp":[0.0,0.04],"signals":{"grip":[0.02,0.03]},"segments":[{"start_ms":0,"end_ms":80,"label":"close"}]}
```

## 검증 규칙

PASS는 실행한 규칙의 통과다. WARN은 사람이 확인할 후보, FAIL은 데이터 또는 읽기 실패, SKIP은 적용할 수 없거나 실행하지 않은 항목이다. 전체 통과를 하나의 정책 성능 점수로 환산하지 않는다.

| 검사 | 기준 |
|---|---|
| rows, finite, schema | 행 수, 유한값, 제공된 LeRobot 수치 필드의 차원 |
| clock, interval | 기록 또는 파생 시각의 증가 순서와 간격 중앙값 대비 25% 편차 |
| video, pts, file | 기본은 영상 헤더, --deep은 전체 디코딩, PTS 순서, 참조 해시가 제공된 SubtaskBench의 파일 비교 |
| geometry | 회전 직교성 및 행렬식, 단위 쿼터니언, 행 사이 8 cm 초과 이동 후보 |
| sensor | 개별 신뢰도 0.7 미만, 카메라 시각 차이 20 ms 초과, 원본 품질 플래그 |
| joint, FK | URDF의 위치와 평균 속도 한도, 비교 가능한 Panda 목표가 있을 때 위치 5 mm와 방향 3° |
| FK.window | 지정 시각 이후 첫 행까지 모든 원본 행의 FK 오차 기준을 검사한다. 속도와 충돌은 포함하지 않는다. |
| annotation | 시작·종료 시각이 누락되거나 유한한 수가 아니면 실패한다. 초 단위 시각이 없으면 범위 검사를 건너뛴다. 길이 추정치를 벗어난 구간 및 역전 구간은 경고로 표시한다. 경고만으로 라벨을 자르지 않는다. |

`audit OUT --deep --resume`은 에피소드마다 JSON을 저장하고 HTML과 summary.json을 갱신한다. 재개 시 경로, 파일 크기, 수정 시각, 옵션과 관련 소스 코드 지문을 활용한다. 동일 크기와 수정 시각을 유지한 변경을 탐지하려면 새 출력 폴더에서 전체 검사를 시작한다. 같은 폴더에 대한 두 번째 검사와 다른 검사 범위로 재개하는 요청은 거부한다. 첫 실행에서 --ids를 생략하면 전체 목록을 선택한다. 0.2의 --resume에서는 --ids를 생략하면 selection.json에 저장한 대상만 이어서 검사한다. 이전에 등록한 시연이 사라지면 해당 ID를 알린다. 결과 JSON의 내용이 바뀌었거나 확인용 해시가 없는 시연은 다시 검사한다. 빈 목록은 오류다. 작업 성공, 충돌, 동적 균형, 센서 교정의 절대 정확도, 학습 효과는 검증 대상에서 제외했다.

`issues`는 저장된 검사에서 경고와 실패 사례를 가져온다. --deep으로 전체 검사, --id로 단일 시연을 선택한다. --limit은 1~100, --offset은 0부터 시작한다. 결과마다 첫 12개 행을 표시한다. `similar`는 요청한 행과 가장 가까운 대표 프레임을 reference에, 서로 다른 시연의 일치 후보를 results에 반환한다. --limit으로 1~50개를 선택한다. 두 명령 모두 새 추론을 실행하지 않는다.

## 검사 전후 비교

완료된 두 검사 폴더를 시연 ID와 검사 키로 대조한다. 원본이나 추론 환경 없이 JSON 기록만 사용한다. 기본 검사끼리 또는 전체 검사끼리 비교하는 것이 좋다.

```bash
./robotctl diff ../Deep ../Validation --summary --html ./comparison.html
./robotctl diff ./baseline ./candidate --gate --summary
```

- 첫 명령은 검사 모드가 다른 두 보고서의 차이를 확인하는 예다. 두 번째 명령은 작업 전후로 별도 폴더에 저장한 같은 모드의 검사에 쓴다. HTML은 기존 파일을 덮어쓰지 않는다. `--summary`를 빼면 시연과 검사별 세부 정보도 JSON으로 표시한다.
- PASS, WARN, FAIL 사이 변화만 심각도에 포함한다. 건너뛰거나 사라진 기존 문제는 미확인으로 집계한다. 새 항목이나 이전에 건너뛴 항목에서 발생한 경고와 실패는 별도 표시한다. 같은 심각도에서 메모·발생 수·행이 달라진 문제도 분리한다.
- 무결성 검사에서 에피소드별 해시가 맞지 않거나 결과가 중복·누락된 경우, 합계가 다르거나 검사가 미완료인 경우 종료 코드 2로 중단한다. 해시 도입 이전의 기록은 비교할 수 있고 별도 표시한다.
- `--gate`는 이후 검사에 FAIL이 있거나 모드·시연 구성·분류·행 수·시간축 종류가 달라진 경우, 해시가 없거나 이전에 실행한 검사가 빠진 경우, 심각도가 높아지거나 새 문제 또는 같은 심각도의 내용 변경이 있으면 종료 코드 2를 반환한다. 이유는 gate_reasons에 담긴다. 그대로 남은 경고와 양쪽 모두 건너뛴 항목만으로는 중단하지 않는다. 이 비교는 원본과 검사 코드의 동일성을 보장하지 않는다.

## 추론과 검색

### 화면에서 분할 작업 만들기

1. `./robotctl view`로 시연을 연다. 예제는 cup-252의 77행, wrist 카메라다. 카메라 옆 **분할**을 누르면 재생이 멈춘다. 카메라 여러 대를 함께 보던 경우 분할 창에서 하나를 고른다.
2. 물체와 배경 일부를 포함하도록 사각형을 그린다. 물체 안쪽을 눌러 전경점을 지정한 뒤 **마스크 확인**을 누른다. 민트색이 배경까지 덮거나 마스크가 비면 영역이나 점을 바꾼다. 화면 크기와 관계없이 원본 픽셀 단위로 저장한다.
3. **작업 JSON 저장**을 누른다. 파일을 저장한 폴더에서 `robotctl plan segment-cup-252-77.json`으로 검토하고 `robotctl submit segment-cup-252-77.json`으로 실행한다. 소스판은 robotctl 경로를 지정한다. JSON은 YAML로도 읽힌다. 이 CPU 작업만 사용하는 소스판에서는 `ROBOTOPS_MODELS=0`으로 모델 패키지 설치를 생략할 수 있다.
4. 발급된 작업 ID로 `robotctl verify ID`와 `robotctl preview ID ./mask.html --step 0`을 실행한다.

미리보기는 등록된 시연에서 한 행만 CPU로 처리하고 임시 파일을 정리한다. 저장한 JSON에는 해당 행과 카메라, 박스와 선택한 전경점만 작업 설정으로 담긴다. 브라우저는 큐에 제출하지 않는다. 4096×2160 픽셀을 넘는 이미지와 합성 데모에서는 미리보기를 지원하지 않는다. 분할은 자동으로 물체의 종류를 인식하거나 추적하지 않는다.

GrabCut에 전경을 직접 지정하려면 examples/night.yaml의 foreground_disks를 참고한다. 프레임마다 원본 픽셀 좌표로 [중심 x, 중심 y, 반지름]을 하나씩 지정한다. 원 전체가 box 안에 있어야 한다. 주황색 원 내부는 전경으로 고정하고 반지름 두 배 범위는 전경 후보로 사용한다. 입력 없이 box만으로 실행할 수도 있다. 컵 예제는 사람이 지정한 전경 힌트를 포함하므로 자동 물체 인식 성능을 평가하는 데 사용할 수 없다. 빈 마스크는 결과 표에 표시한다.

각 추론 단계의 preview.html에서 상대 깊이, 광류, 추적점, 분할과 DINOv2 및 SigLIP의 이미지 간 유사도를 확인한다. 광류는 연속한 두 입력 사이의 픽셀 이동이며 초당 속도로 환산하지 않는다. 두 모델의 점수는 각 모델 안에서 비교한다. 첫 16행까지 표시한다. `./robotctl preview ID ./check.html --step 1`은 0부터 세어 두 번째 단계의 저장된 결과와 원본을 확인해 새 HTML을 만든다. 기존 출력은 덮어쓰지 않는다. NPY 파일의 해시, 크기와 유한값을 확인하고, 입력 이미지 해시가 있는 작업은 화면에 나오지 않는 17번째 이후 입력까지 전부 대조한다. 빈 마스크는 전체 입력 기준으로 집계한다. 실험 기록의 빈 마스크 버튼에서 첫 해당 행으로 이동할 수 있다.

```python
from robotops import load, validate
from robotops.hub import Hub
episode = load("cup-252")
evidence = validate(episode)
hub = Hub()
features = hub.run("embedding", [episode.frame(i) for i in (72, 77)])
print(features.shape, hub.last)
hub.unload()
```

| 작업 | 구현 | 출력 |
|---|---|---|
| depth | Depth Anything V2 Small | 상대 깊이 |
| embedding | DINOv2 Base | CLS 특징 |
| siglip | SigLIP 2 Base | 비전 인코더 풀링 특징 |
| flow | Farnebäck | 연속 입력 쌍의 2D 변위 |
| track | Shi–Tomasi 및 Lucas–Kanade | 원본 픽셀 좌표 x, y와 추적 유효 표시 0 또는 1 |
| segment | GrabCut | x, y, 너비, 높이 박스 기반 마스크 |

track 결과의 세 번째 값이 1인 점만 사용한다. 중심이 화면 밖으로 나가거나 추적이 실패하면 이후에도 해당 점의 유효 표시는 0이다. 이때 남은 좌표는 사용하지 않는다. valid_points는 입력 행별 유효 추적점 수다. 0.6.0 이하에서 계산한 추적 캐시는 새 버전에서 다시 계산한다.

depth, embedding, siglip은 부동 소수점 연산 때문에 배치 크기에 따라 결과가 조금 달라질 수 있다. 0.6.2부터 요청한 배치 크기와 전체 입력 수 중 작은 값을 캐시 키에 포함한다. 이전 신경망 캐시는 첫 사용 시 다시 계산한다. 실제로 실행된 각 배치 크기는 predictions.json의 batch_sizes와 미리보기 실행 기록에서 확인한다. 메모리가 부족하면 두 부분으로 나누어 다시 시도하고 성공한 배치 순서를 기록한다. 캐시를 재사용할 때도 원래 계산의 분할 기록을 표시한다. 입력 한 장에서도 실패하면 해당 단계가 실패한다.

모델은 로컬에 있는 가중치를 사용한다. 미리 받을 때는 `./robotctl download depth REVISION`처럼 40자리 모델 커밋을 지정한다. 자동 장치 선택은 CUDA, MPS, CPU 순이다. 추론 배열을 재사용하기 전에 SHA-256, 크기, 형식과 유한값을 확인한다. 불완전한 캐시와 이전 버전의 무결성 정보가 없는 캐시는 처음 한 번 다시 계산한다. 추론 결과는 입력 RGB, 가중치 버전, 패키지 버전, 장치와 옵션에 따라 캐시한다. GPU 메모리가 부족하면 배치를 나눠 다시 시도한다. 1장도 처리할 수 없으면 실패를 기록한다. OpenCV는 macOS의 FFmpeg 라이브러리 중복을 피하려고 별도 프로세스로 실행한다.

`./robotctl index OUT --samples 3`은 각 시연의 15%, 50%, 85% 시점을 뽑고 한 카메라에서 DINOv2 특징을 추출한다. index.html은 다른 시연 중 유사도가 가장 높은 10개를 표시한다. embeddings.npy의 행 순서는 frames.json과 같다. 동일 장면, 동일 작업, 중복 시연을 자동 확정하지 않는다. 로컬 HTML에는 데이터셋 이미지가 포함되므로 원본 데이터의 이용 조건을 따른다.

시연을 추가한 뒤 같은 명령을 실행하면 파일 크기, 수정 시각, 카메라 경로, 샘플 수와 모델 리비전이 같은 시연의 이미지와 특징을 로컬 상태 폴더에서 재사용한다. 파일 내용만 변경되고 크기와 수정 시각은 그대로인 경우 --force로 대표 프레임을 다시 읽는다. 추론은 입력 이미지 캐시를 사용할 수 있다. --ids로 일부를 선택하면 그 시연만 포함하는 새 색인을 만들므로 별도 출력 경로를 쓴다. 오류가 생기면 기존 색인을 유지하고 last-error.json에 실패 목록을 남긴다. 성공한 시연만으로 갱신하려면 --allow-partial을 지정한다. 시연이 하나도 없으면 색인을 교체하지 않는다.

## 실험 실행과 이력

- examples/night.yaml은 검증 및 추론 예제다. examples/all.yaml은 모든 에피소드의 전체 디코딩 예제다. 제출 시 검사 대상 ID 목록과 카메라 및 모델 리비전을 작업별 job.json에 고정한다. 파일 내용 자체는 복제하지 않으므로 실행 전 원본 교체는 피한다. 한 호스트의 동일한 작업 폴더에서 한 작업씩 실행한다. GPU 가용량에 따라 여러 호스트로 자동 배치하지 않는다.
- `./robotctl verify ID`는 완료한 작업의 설정, 저장된 Python 소스, 각 단계 아래의 전체 일반 파일과 SHA-256을 검사한다. 단계별 파일 목록은 작업 폴더의 evidence에 보관한다. 파일 추가, 삭제, 수정 또는 심볼릭 링크가 있으면 작업 완료와 재개를 거부한다. 결과 폴더에 별도 메모나 새 미리보기를 저장하지 않는다. 작업 폴더 밖의 파일, 패키지 환경, 빈 하위 디렉터리는 검증하지 않는다. 로컬 기록이므로 상태 파일까지 함께 고친 경우를 보증할 수 없다.
- 결과 지문을 남기기 전에 실행한 0.4.1 이하 작업은 조회할 수 있지만 새 검증과 재개에는 사용할 수 없다. 설정 지문이 일치하는 작업은 `retry ID`로 처음부터 실행할 수 있다. 외부 파일을 쓰는 명령이라면 실행 전에 부수 효과를 확인한다.
- `./robotctl logs ID`, `results ID`, `cancel ID`, `resume ID`, `retry ID`를 지원한다. resume은 완료한 단계와 검사한 에피소드를 재사용한다. 소스를 변경한 뒤에는 retry로 새 실행을 만든다. 대기 중 취소는 즉시 반영한다. 실행 중 취소와 워커 강제 종료 시 별도 감시 프로세스가 실행 단계의 프로세스 그룹을 종료한다. 새 세션을 따로 만든 외부 프로그램은 이 그룹을 벗어날 수 있다. 강제 종료 뒤에는 worker로 이전 실행 상태를 interrupted로 정리하고 부수 효과를 확인한 후 명시적으로 재개한다. 완료하지 못한 단계는 처음부터 다시 실행될 수 있다. 검사에 FAIL이 있으면 해당 작업의 뒤 단계가 실행되지 않는다. WARN은 계속 진행한다. 상태 JSON이 손상된 작업은 unreadable로 표시하고 다른 작업은 계속 처리한다. 사용자 지정 command는 신뢰하는 로컬 YAML의 argv만 사용하고 결과 파일은 작업 디렉터리에 저장한다. 부수 효과가 있는 command를 자동으로 재실행하지 않는다.
- 각 작업의 step-00, step-01 폴더에 실제 결과를 둔다. completed는 실행 종료를 뜻한다. 데이터 검증 결과는 summary.json의 FAIL과 WARN을 확인한다. check와 audit을 CLI에서 직접 호출하면 FAIL이 있을 때 종료 코드 2를 반환한다.
- 소스 ZIP에서 `./robotctl remote SSH_ALIAS examples/night.yaml --dry-run`으로 파일 목록과 실행 단계를 확인한다. 이 옵션은 원격 접속 없이 로컬에서 끝난다. 소스 트리와 uv.lock이 필요하다. `./robotctl remote SSH_ALIAS examples/night.yaml`은 명시적으로 지정한 호스트로 패키지 코드, 잠금 파일, YAML을 보낸다. 새 폴더에서 uv로 환경을 만들고 실행 후 결과를 rsync로 가져온다. 등록된 호스트 키, 비대화형 SSH, rsync, uv, 원격 데이터와 모델이 필요하다. 패키지 파일, 프로젝트 설정, 잠금 파일과 검토한 YAML을 다시 직렬화해 전송한다. YAML에는 비밀값을 넣지 않는다. 원본 영상, 모델 가중치와 로컬 레지스트리는 전송하지 않는다. 이 환경에서 실서버 검증은 하지 않았다.
- `./robotctl lineage ID REGISTRY_URL`은 Robot Lineage SDK로 로컬 실행 영수증을 준비한다. 실제 게시에는 --publish와 해당 저장소 인증이 필요하다. 저장한 영수증과 참조 목록은 매번 완료 기록에서 다시 계산한 내용과 대조한다. 설정, 모델 제공자와 리비전, 소스나 결과의 변경 또는 대상 불일치를 발견하면 게시 요청 전에 중단한다. 작업별 잠금으로 동시 생성을 막고 같은 실행 ID를 유지한다. 0.4.1 이하 작업의 기존 영수증은 덮어쓰지 않는다. 이 도구가 로컬 파일에 임의의 정식 데이터 릴리스 ID를 부여하지 않는다.
- `./robotctl inspect PATH OUT.json`은 로컬 Python 정의와 import, Markdown 또는 텍스트 PDF의 섹션과 키워드, 관련 링크 위치를 추출한다. 논문 내용 검증, OCR, 코드 실행은 수행하지 않는다. `--html OUT.html`을 함께 지정하면 로컬에서 열어 이름과 경로로 찾을 수 있다. `./robotctl lookup OUT.json "training config" --kind class`는 두 단어를 모두 포함하는 클래스를 검색한다. kind는 file, class, method, function, import, section, term, link, error 중 하나를 선택한다. 크기가 50 MiB를 넘는 파일과 파싱에 실패한 자료는 error 목록에서 확인한다. 프로젝트 전체를 스캔할 때 숨김 폴더와 빌드 결과, 심볼릭 링크는 건너뛴다.
- `./robotctl mcp`는 stdio 서버다. 목록 조회, 단일 에피소드 검사, 저장된 경고 및 실패 조회(list_issues), 유사 장면 조회(find_similar), 작업 상태, 명시적으로 요청한 추론 제출을 제공한다. MCP 클라이언트가 셸 환경을 전달하지 않는 경우 실행 파일의 절대 경로와 ROBOTOPS_HOME, ROBOTOPS_REPORTS 등 사용자 설정을 클라이언트 설정에 명시한다. Mac의 로컬 실행 파일은 기본 상태와 보고서 위치를 자동으로 지정한다. 해당 프로젝트의 .agents/skills/robotops-local에서 사용 지침을 볼 수 있다.

## 확장 지점

data.py의 Source와 Episode가 파일별 스키마를 공통화한다. geometry.py의 자세 행렬은 자식 좌표를 부모 좌표로 옮겨 쓴다. fk는 행별 관절값과 중복 없는 관절명을 받고, URDF의 가동 축을 정규화한다. 명시한 관절값을 우선하며 빠진 mimic 관절은 기준 관절과 multiplier, offset을 적용한다. 고정형, 회전형, 연속 회전형, 직선형을 지원한다. pose와 inverse는 강체 변환을 전제로 한다. project는 단일 카메라와 배치 카메라를 지원한다. 카메라별 점군은 (B,N,3), 카메라당 점 하나는 (B,3)으로 지정한다. 렌즈 왜곡은 보정하지 않는다. 회전은 라디안, 위치는 m, 쿼터니언 관례는 xyzw다. 원본의 단위와 좌표 관례가 다르면 어댑터에서 명시적으로 처리한다. `validate(episode, checks=[my_check])`의 사용자 함수는 key, status, note, count, frames가 있는 딕셔너리 목록을 반환한다.

뷰어의 Three.js 라이선스는 robotops/web/THREE-LICENSE.txt에 있다. 데이터, 로봇 메시와 가중치는 각 제공처의 조건을 따른다.
