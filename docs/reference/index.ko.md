# 코드와 문서 색인

[작업별 색인](../guide.ko.md) · [개발 환경](../development.md)

## 로컬 자료 색인과 원본 확인

```sh
./robotctl inspect ./robotops ./sources.json --html ./sources.html
./robotctl lookup ./sources.json "geometry" --kind function --limit 20
./robotctl verify --index ./sources.json --root ./robotops
```

`inspect`는 Python 정의와 import, Markdown 또는 텍스트 PDF의 섹션·키워드와 관련 링크 위치를 추출한다. 논문 내용 검증, OCR, 코드 실행은 수행하지 않는다. 숨김 파일·숨김 폴더와 node_modules, build, dist, `__pycache__`, 심볼릭 링크는 디렉터리 검색에서 제외한다. 크기가 50 MiB를 넘는 파일과 파싱 실패는 `--kind error`에서 확인한다.

`--html`은 이름과 경로를 검색하는 오프라인 페이지를 만든다. JSON과 HTML은 기존 파일이나 심볼릭 링크를 덮어쓰지 않는다. 두 파일을 함께 요청하면 각각 임시 파일에 쓰기를 마친 뒤 저장한다. 두 번째 저장이 실패하면 이번에 만든 첫 번째 파일을 회수한다. 프로세스 강제 종료나 전원 차단 시에는 일부가 남을 수 있다.

`lookup`은 이름과 경로에 검색어가 모두 포함된 항목을 찾는다. `--kind`에는 file, class, method, function, import, section, term, link, error 중 하나를 넣는다. `--offset`은 건너뛸 개수이며 `--limit`은 한 번에 1~200개다.

`verify --index`의 `--root`에는 처음 색인한 디렉터리나 단일 파일의 현재 위치를 지정한다. 경로가 바뀌어도 같은 상대 경로와 SHA-256이면 `matched`로 센다. 파일 추가·누락·변경, 해시가 없거나 읽을 수 없는 파일 등은 `differences`에 표시하고 종료 코드 2를 반환한다. 색인 당시 파싱 오류는 `parse_errors`에 따로 표시한다. 이 검사는 파일 내용의 일치 여부만 확인한다. 색인의 설명이나 HTML이 정확하다는 보증은 아니다.

0.15.0부터 Python의 상대 import에서 앞의 점을 유지하고 선언한 행 번호를 표시한다. 문서 제목은 처음 250개, GitHub·arXiv·Hugging Face 링크는 처음 100개의 고유 주소와 첫 위치를 수록한다. Markdown에서는 코드 블록을 제외하고 제목과 링크를 찾는다. PDF의 줄 번호는 텍스트 추출 결과를 기준으로 한다. 이전 색인에 위치가 없으면 비워 둔다.

작업 파일에 아래 단계를 넣으면 작업 설정 파일 기준으로 경로를 읽고, 전달본의 **색인 검색**에서 HTML을 열 수 있다. 결과 JSON에 원본의 전체 본문은 없지만 파일명과 코드 식별자, 제목, 링크가 포함된다. 전달 전 내용을 확인한다.

```yaml
steps:
  - task: inspect
    path: ./robotops
```
