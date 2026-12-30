# RobotOps 사용 안내

RobotOps에서 로봇의 동작을 영상과 신호로 확인하고, 문제가 생긴 구간을 골라 실험에 쓸 수 있다. 나중에 결과를 열면 어떤 데이터와 코드로 만들었는지 추적할 수 있다.

## 처음 열 때

1. Mac에서는 **Datasets**에서 등록된 데이터셋을 연다. Linux에서는 [설치 가이드](agent-setup.md)에 따라 브라우저로 접속한다. **Settings → Appearance → Language → 한국어**에서 UI 언어를 바꿀 수 있다. 원본과 주석은 그대로 유지된다.
2. 그래프에서 이상한 지점을 누르고 화살표로 한 행씩 움직이며 영상과 3D 경로를 비교한다. 패널 제목을 다른 패널 중앙에 놓으면 교환하고, 가장자리에 놓으면 분할한다.
3. 반복해서 검토할 자료는 에이전트에게 등록을 요청하거나 **Datasets → Add folder**에서 로컬 폴더를 고른다. 목적마다 배치를 저장하고, 구간에 캡션과 서브태스크를 붙인다. 시작 행과 끝 행을 모두 포함한다.
4. 오른쪽 위 말풍선을 눌러 실험에 쓸 **릴리스**를 요청하고 입력과 비용을 확인한 뒤 승인한다. 한 머신의 같은 파일시스템에 있는 자료를 조합할 수 있다. 여러 프로젝트가 한 릴리스를 참조할 수 있다. 원본이 바뀌면 검증에 실패하므로 백업은 별도로 보관한다.
5. **Projects**에서 실행에 사용한 버전과 결과물, HTML 보고서를 함께 확인한다. **Settings → Machines**에서 서버를 연결하면 **Projects**와 **Datasets**에서 로컬과 원격 항목을 함께 검색할 수 있다. 각 항목에 표시된 머신에서 자료를 열며, 오프라인 항목은 마지막 동기화 정보만 보여준다.

**AI 사용량**에서 호출 횟수, 반복 응답, 응답 토큰 추정치를 먼저 확인한다. 사람이 직접 실행한 CLI 호출도 포함된다. 모델 사용량은 별도로 가져온 제공자 기록이다. 특정 응답을 이해하는 데 든 추론량은 알 수 없다.

## 작업별 문서

| 작업 | 먼저 읽을 문서 | 세부 규칙 |
| --- | --- | --- |
| 설치와 실행 | [Mac](../macos/README.md) · [Linux](agent-setup.md) | [SSH](machines.md) · [보안](security.md) |
| AI에 작업 맡기기 | [CLI와 MCP](agent-workflows.md) | [클라이언트 연결](agent-connect.md) · [사용량](ai-usage.md) |
| 영상과 3D 보기 | [뷰어 조작](viewer.md) | [카메라 보정과 투영](reference/camera.ko.md) |
| 입력 추가 | [등록과 신호 내보내기](reference/sources.ko.md) | [외부 로더와 스트림](primitive-loaders.md) |
| 주석과 릴리스 | [수정과 발행](workspace-writes.md) | [보관·만료·삭제](releases.md) · [작업 진행](workspace-activity.md) |
| 데이터 검사 | [검증 규칙과 진행 상태](reference/validation.ko.md) | [검사 보고서와 비교](reference/reports.ko.md) |
| 추론과 검색 | [모델과 출력](reference/models.ko.md) | [메모리와 저장 공간](reference/resources.ko.md) · [유사 장면](reference/search.ko.md) |
| 작업 실행 | [큐와 재개](reference/jobs.ko.md) | [완료 결과 검증](reference/verification.ko.md) |
| 실험 결과 | [아티팩트](artifacts.md) | [작업 영수증](lineage.md) |
| 개발 | [모듈과 테스트](development.md) | [코드 색인](reference/index.ko.md) · [확장과 가속](reference/development.ko.md) |

명령 예시는 저장소 루트 기준이다. 카탈로그에 없는 예제 ID는 실제 ID로 바꾼다. 원본 없이 확인하려면 [격리된 CPU 실습](quickstart.md)을 사용한다.
