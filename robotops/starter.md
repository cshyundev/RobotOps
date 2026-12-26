# 원판 옮기기 실습

합성 시연을 등록하고 사람이 검토할 경고를 찾은 뒤 CPU에서 광류·추적·분할을 실행한다. 카메라 이름은 `top`, 해상도는 400×240, 전체 길이는 120행이다. 행 번호는 0부터 시작한다. 모형의 추적 신뢰도는 57~59행에서 의도적으로 낮췄다. 실제 로봇의 성능을 측정한 데이터는 아니다.

## 한 번 실행하기

macOS 또는 Linux에서 RobotOps 소스 폴더와 이 폴더를 나란히 둔다. 실습 폴더 이름은 `RobotOps-starter`로 둔다. RobotOps 소스 폴더에서 아래 블록 전체를 복사해 실행한다. wheel로 설치했다면 블록 안의 `ctl=./robotctl`을 `ctl=robotctl`로 바꾼다. 위치가 다르면 `project`를 실습 폴더의 절대 경로로 지정한다.

```bash
(
  set -eu
  ctl=./robotctl
  project="$PWD/../RobotOps-starter"
  run=$(mktemp -d "$project/run.XXXXXXXX")
  export ROBOTOPS_HOME="$run/state"
  export ROBOTOPS_WORKSPACE="$run/empty"
  export ROBOTOPS_BENCH="$run/empty"
  export ROBOTOPS_REPORTS="$run/reports"
  export ROBOTOPS_MODELS=0
  "$ctl" add puck "$project/puck.npz"
  "$ctl" verify --signals "$project/signals"
  "$ctl" audit "$ROBOTOPS_REPORTS/Validation" --ids puck --json
  "$ctl" issues --id puck --sources
  "$ctl" plan "$project/job.yaml"
  id=$("$ctl" submit "$project/job.yaml" --queue-only)
  "$ctl" worker
  "$ctl" wait "$id" --timeout 0
  "$ctl" verify "$id" --inputs --sources
  "$ctl" export-job "$id" "$run/result"
  "$ctl" verify --folder "$run/result"
  printf '\n%s\n' "$run/result/index.html"
)
```

매번 실습 폴더에 새 `run.*` 폴더를 만들어 기존 작업 큐와 분리한다. 첫 설치에는 Python 패키지가 필요하다. 학습하거나 모델 가중치를 받지 않는다. 괄호가 닫히면 환경 변수는 원래대로 돌아간다.

## 확인할 결과

- 마지막 줄에 나오는 `result/index.html`을 브라우저로 연다. 검사 보고서에서 `tracking_confidence` 경고 한 건과 57·58·59행이 보인다.
- 두 번째 단계의 미리보기에는 선택한 세 행의 광류, 추적점, 분할 결과가 있다. 분할은 `job.yaml`에 지정한 박스와 프레임별 힌트를 이용한다.
- `puck.npz`에는 합성 시각과 카메라, 숫자 채널 세 개가 들어 있다. 일반 NPZ로 읽으면 파일에 저장한 시각은 `recorded`로 표시된다. `signals`는 같은 시연에서 영상만 제외한 교환용 자료로 합성 시각의 원래 구분인 `nominal`과 구간 레이블 세 개를 보존한다.

## 다른 시연에 적용하기

`job.yaml`의 두 단계에서 이름 `puck`을 새로 등록한 ID로 바꾼다. 카메라와 행 번호를 확인하고 박스와 힌트는 새 영상에서 다시 고른다. `plan`으로 입력과 예상 작업을 확인한 뒤 제출한다. 결과 폴더만 옮겼다면 `robotctl verify --folder 경로`로 산출물을 확인할 수 있다. 원본 대조에는 등록했던 입력과 경로가 필요하다.
