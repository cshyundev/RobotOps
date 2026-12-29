# 확장과 가속

[작업별 색인](../guide.ko.md) · [모듈과 테스트](../development.md)

## 확장 지점

3D 뷰어는 URDF의 `visual`에서 상자, 원기둥, 구와 URDF 디렉터리 내부의 메시를 읽는다. `package://` 접두사는 제거하고 나머지를 이 디렉터리 기준으로 찾는다. ROS 패키지 검색은 하지 않는다. 경로가 잘못되거나 치수 오류가 있으면 해당 링크와 형상 순번을 안내하고 나머지는 계속 표시한다. 파일을 복구한 뒤 시연을 다시 열면 된다. 큰 메시는 면을 최대 3,500개 수준으로 단순화한다. `collision` 형상을 표시하거나 충돌을 판정하는 기능은 없다.

data.py의 Source와 Episode가 파일별 스키마를 공통화한다. geometry.py의 자세 행렬은 자식 좌표를 부모 좌표로 옮겨 쓴다. fk는 행별 관절값과 중복 없는 관절명을 받고, URDF의 가동 축을 정규화한다. 명시한 관절값을 우선하며 빠진 mimic 관절은 기준 관절과 multiplier, offset을 적용한다. 고정형, 회전형, 연속 회전형, 직선형을 지원한다. pose와 inverse는 강체 변환을 전제로 한다. project는 단일 카메라와 배치 카메라를 지원한다. 카메라별 점군은 (B,N,3), 카메라당 점 하나는 (B,3)으로 지정한다. 렌즈 왜곡은 보정하지 않는다. 회전은 라디안, 위치는 m, 쿼터니언 관례는 xyzw다. 원본의 단위와 좌표 관례가 다르면 어댑터에서 명시적으로 처리한다. `validate(episode, checks=[my_check])`의 사용자 함수는 key, status, note, count, frames가 있는 딕셔너리 목록을 반환한다.

뷰어의 Three.js 라이선스는 robotops/web/THREE-LICENSE.txt에 있다. 데이터, 로봇 메시와 가중치는 각 제공처의 조건을 따른다.


## 선택적 Rust 가속

macOS·Linux 소스 checkout에서 Rust stable과 시스템 링커를 준비한다. 빌드할 때는 뷰어가 사용하는 CPython 3.12 환경을 활성화한다. 최초 빌드 시에는 로컬에 없는 Cargo 의존성을 다운로드한다.

```sh
python native/build.py
python -c 'from robotops.wire import numeric; assert numeric is not None; print(numeric.__module__)'
```

`robotops._robotops_native`가 표시되면 뷰어를 다시 시작한다. Python의 NumPy에서 반올림한 배열 및 반올림하지 않은 시각 배열을 인코딩한다. 크기가 128개 미만이거나 지원하지 않는 형식은 Python에서 변환한다. Rust 소스나 Python 환경이 바뀌면 다시 빌드한다. 컴파일된 확장은 환경에 따라 달라지므로 소스 ZIP과 Git 이력에 포함하지 않는다.

병렬 디코딩과 캐시를 사용하는 고해상도 다중 카메라는 0.30.0보다 메모리가 더 필요할 수 있다. 이전 버전에서 제출한 작업을 재개할 때에는 기존 소스 검증을 유지한다. 기존 작업은 해당 버전 환경에서 마무리하거나 새 버전에서 새 작업으로 제출한다.
