"""Short, offline command guide shared by the top level and each subcommand."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def release():
    """A source checkout can take precedence over a different installed wheel."""
    root = Path(__file__).resolve().parents[1]
    project = root / "pyproject.toml"
    if project.is_file() and (root / "robotctl").is_file():
        import tomllib

        try:
            info = tomllib.loads(project.read_text(encoding="utf-8"))["project"]
            if info["name"] == "robotops-local":
                return info["version"]
        except (KeyError, OSError, ValueError, TypeError):
            pass
    try:
        return version("robotops-local")
    except PackageNotFoundError:
        return "unknown"


GROUPS = {
    "시작하기": {
        "commands": "공개 명령과 입력 옵션을 JSON으로 보기",
        "demo": "합성 시연을 열거나 CPU 실습 폴더 만들기",
        "doctor": "설치 환경과 데이터 경로, 로컬 모델 확인",
        "selftest": "임시 작업 공간에서 설치와 실행 흐름 점검",
        "view": "등록된 시연을 로컬 뷰어에서 열기",
    },
    "자료 관리": {
        "artifact": "중앙 결과물 저장·조회, 실행 출처, 저장소 연결과 이전 후보 조사",
        "workspace": "프로젝트, 원본 지문, 릴리스, 주석, 화면과 리포트 관리",
        "catalog": "시연 ID와 제목, 데이터셋 목록 보기",
        "sources": "입력 경로와 누락·부분 등록 상태 확인",
        "add": "기존 파일이나 폴더를 이름으로 등록",
        "relocate": "이동한 원본의 등록 경로 변경",
        "remove": "원본은 유지하고 등록 해제",
        "export": "시연의 숫자 신호와 시각, 구간 내보내기",
    },
    "검사와 검토": {
        "check": "시연 한 편의 검사 항목과 판정 보기",
        "audit": "여러 시연을 검사하고 결과 폴더에 저장",
        "issues": "저장된 경고와 실패에서 문제 행 찾기",
        "watch": "검사 진행 확인 또는 중단된 검사 재개",
        "diff": "두 검사 결과에서 달라진 판정과 행 비교",
        "report": "검사 결과를 HTML 또는 JSON으로 내보내기",
        "verify": "작업·보고서·색인·신호의 저장 파일 검증",
    },
    "실험과 작업 큐": {
        "plan": "작업 설정과 입력, 예상 저장 공간 점검",
        "submit": "작업을 제출하고 실행 ID 받기",
        "worker": "대기 작업 실행. 한 건만 실행하려면 --id ID",
        "status": "작업 상태 또는 전체 큐 요약 보기",
        "wait": "한 작업이 끝날 때까지 상태 관찰",
        "logs": "작업 로그의 마지막 부분 읽기",
        "results": "단계별 결과 파일 목록 보기",
        "preview": "저장된 추론 결과의 미리보기 다시 만들기",
        "export-job": "완료한 작업을 검증 후 새 폴더로 복사",
        "cancel": "대기 중이거나 실행 중인 작업 취소 요청",
        "resume": "멈춘 작업을 같은 ID로 이어서 실행",
        "retry": "같은 설정을 새 ID로 처음부터 다시 실행",
    },
    "영상 검색과 모델": {
        "index": "대표 프레임을 추출해 검색 색인 만들기",
        "similar": "저장된 색인에서 다른 시연의 유사 장면 찾기",
        "gpu": "사용할 수 있는 추론 장치 확인",
        "models": "로컬 모델 파일 위치 확인",
        "download": "지정한 리비전의 모델 파일 내려받기",
    },
    "자료 조사와 연동": {
        "inspect": "로컬 자료를 읽고 검색용 색인 만들기",
        "lookup": "inspect 색인에서 이름과 위치 검색",
        "mcp": "표준 입출력으로 로컬 MCP 서버 시작",
        "fetch": "HTTPS 파일을 받고 SHA-256 대조",
        "machine": "SSH 머신 연결·동기화·상태와 원격 작업 관리",
        "remote": "SSH로 원격 작업 전달. 미리보기는 --dry-run",
        "lineage": "완료 작업의 로컬 영수증 검증·생성. 게시할 때만 URL과 --publish",
    },
}
DESCRIPTIONS = {name: text for group in GROUPS.values() for name, text in group.items()}

NOTES = {
    "machine": "robotctl machine schema · robotctl machine list · robotctl machine inventory",
    "artifact": "robotctl artifact schema · robotctl artifact search · robotctl artifact gc --dry-run",
    "workspace": "robotctl workspace schema · robotctl workspace list · robotctl workspace register --file dataset.json",
    "demo": "실습 폴더를 만들 때는 아직 없는 폴더 경로를 지정하세요.\n  robotctl demo --export-project ./RobotOps-starter",
    "submit": '기본 실행은 대기 중인 다른 작업도 처리할 수 있습니다.\n한 건만 처리하려면 별도 워커가 없는 큐에서 아래처럼 실행하세요.\n  id=$(robotctl submit job.yaml --queue-only) && robotctl worker --id "$id"',
    "worker": "옵션 없이 실행하면 처리 가능한 대기 작업 전체를 실행합니다.\n--id로 선택한 작업이 완료되면 종료 코드 0, 실패·중단은 2입니다.\n다른 워커가 큐를 사용 중이거나 모델 패키지가 필요하면 3입니다.",
    "watch": "진행 상태만 읽으려면 --once를 지정하세요.\n  robotctl watch ./Validation --once",
    "wait": "관찰을 중단해도 작업은 계속됩니다. 완료는 0, 실패·취소·중단은 2,\n시간 초과는 3입니다. 결과 파일은 verify로 따로 확인하세요.",
    "audit": "--ids를 생략하면 등록된 시연 전체를 검사합니다.\n  robotctl audit ./Validation --ids puck --json",
    "verify": "저장 파일만 확인할 때는 아래 명령을 사용하세요.\n  robotctl verify --folder ./result\n등록된 추론 입력은 --inputs, 검사 원본은 --sources,\n기록된 신경망 파일은 --models를 추가해 별도로 대조하세요.",
    "index": "--ids를 생략하면 등록된 시연 전체를 처리합니다.\n  robotctl index ./Search --ids puck --device cpu --samples 3",
    "resume": "새 워커를 시작하지 않으려면 --queue-only를 지정하세요.",
    "retry": "새 워커를 시작하지 않으려면 --queue-only를 지정하세요.",
}


def guide():
    lines = []
    for title, commands in GROUPS.items():
        lines.append(title)
        lines.extend(f"  {name:12} {text}" for name, text in commands.items())
        lines.append("")
    lines.append("세부 옵션은 robotctl 명령 --help로 확인하세요.")
    return "\n".join(lines)


def schema(commands):
    """Keep desktop controls and machine clients in sync with the CLI parser."""
    import argparse

    from .util import STATE

    def field(action, parser):
        group = next(
            (
                i
                for i, g in enumerate(parser._mutually_exclusive_groups)
                if action in g._group_actions
            ),
            None,
        )
        return dict(
            name=action.dest,
            option=action.option_strings[-1] if action.option_strings else None,
            required=action.required and group is None,
            flag=isinstance(action, argparse._StoreTrueAction),
            many=action.nargs in ("+", "*"),
            allow_empty=action.nargs == "*",
            choices=list(action.choices or []),
            default=str(action.default) if action.default is not None else "",
            hint=action.help or "",
            exclusive=group,
        )

    def describe(group, name):
        p = commands[name]
        return dict(
            name=name,
            group=group,
            description=p.description,
            help=p.format_help(),
            fields=[field(a, p) for a in p._actions if a.dest != "help"],
            required_groups=[
                i for i, g in enumerate(p._mutually_exclusive_groups) if g.required
            ],
        )

    return dict(
        version=release(),
        state=str(STATE),
        commands=[
            describe(group, name)
            for group, members in GROUPS.items()
            for name in members
        ],
    )
