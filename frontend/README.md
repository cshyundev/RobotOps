# RobotOps 웹 개발

실행할 때는 Python 서버와 패키지에 포함된 정적 파일만 필요하다. 프런트엔드를 수정할 때 이 디렉터리에서 Node.js와 npm을 사용한다. Node 24와 npm 10에서 확인했다.

```sh
npm ci --ignore-scripts
npm run typecheck
npm run build
npm run check
```

- `src/app.ts`, `review.ts`, `region.ts`는 시연, 검토 패널, 분할 화면이다. `src/frustum.ts`, `projection.ts`에 카메라 좌표 처리와 렌더링이 있다. API 및 좌표 타입은 `src/types.d.ts`에서 관리한다. JSON 응답의 타입은 서버 계약이며 런타임 검증은 서버와 통합 테스트가 담당한다.
- 뷰어는 기존 loopback 서버의 CSP를 유지한다. TypeScript가 기존 순서의 일반 스크립트로 컴파일되며 Three.js r160은 기존 라이선스와 배포 파일을 그대로 사용한다. 실시간 화면의 마크업과 스타일은 `../robotops/web/index.html`, `style.css`에 있다.
- 독립 실행 보고서와 예제는 `templates/`에 HTML, `src/`에 같은 이름의 TS 파일이 있다. 빌드가 컴파일된 코드를 HTML에 포함한다. 비교 보고서는 Python이 HTML을 구성하므로 `src/comparison.ts`를 `../robotops/_comparison_script.py`로 생성한다. 이 파일도 작업 소스 스냅샷에 포함된다.
- HTML ID에서 생성한 `src/elements.d.ts`와 컴파일 결과를 소스와 함께 커밋한다. `npm run check`는 파일을 쓰지 않고 타입 검사와 생성물 일치 여부를 확인한다. 템플릿의 데이터 치환 기호와 스크립트 순서를 유지한다.
- 빌드 후 저장소 루트에서 `python -m pytest -q`를 실행한다. 브라우저 테스트는 Playwright와 Chromium이 필요하다. 실제 데이터 측정 방법은 [벤치마크 안내](../benchmarks/README.md)에 있다.
