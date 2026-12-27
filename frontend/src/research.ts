(() => {
  const data = __RESEARCH_DATA__;
  const $ = <I extends keyof ResearchTags>(id: I) =>
      document.getElementById(id) as HTMLElementTagNameMap[ResearchTags[I]],
    size = 50;
  const names: Record<string, string> = {
    all: "전체",
    file: "파일",
    class: "클래스",
    method: "메서드",
    function: "함수",
    definition: "정의",
    import: "의존 모듈",
    section: "문서 제목",
    term: "주제어",
    link: "링크",
    error: "읽기 실패",
  };
  const make = <K extends keyof HTMLElementTagNameMap>(
    tag: K,
    text: string,
    cls = "",
  ) => {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = text;
    return node;
  };
  const counts: Record<string, number> = { all: data.rows.length };
  for (const r of data.rows) counts[r.kind] = (counts[r.kind] || 0) + 1;
  $("title").textContent = data.source + " · 로컬 색인";
  $("info").textContent =
    (counts.file || 0) +
    "개 파일　·　" +
    ["class", "method", "function", "definition"].reduce(
      (n, k) => n + (counts[k] || 0),
      0,
    ) +
    "개 정의　·　경로는 색인 루트 기준이며 줄 번호는 1부터 시작합니다.";
  let kind = "all",
    page = 0;
  for (const [key, name] of Object.entries(names)) {
    if (!counts[key]) continue;
    const b = make("button", name + " " + counts[key]);
    b.dataset.kind = key;
    b.onclick = () => {
      kind = key;
      draw(0);
    };
    $("kinds").append(b);
  }
  function draw(num: number) {
    page = num;
    const terms = $("query").value.trim().toLowerCase().split(/\s+/);
    const rows = data.rows.filter(
      (r) =>
        (kind === "all" || kind === r.kind) &&
        terms.every((t) => (r.file + " " + r.name).toLowerCase().includes(t)),
    );
    for (const b of $("kinds").querySelectorAll("button"))
      b.setAttribute("aria-pressed", String(kind === b.dataset.kind));
    const total = Math.max(1, Math.ceil(rows.length / size));
    $("count").textContent = rows.length
      ? "검색 결과 " + rows.length.toLocaleString() + "개"
      : "검색 결과가 없습니다. 검색어나 유형을 바꿔 보세요.";
    const header = make("div", "", "row");
    for (const t of ["유형", "이름", "파일", "위치"])
      header.append(make("span", t));
    $("rows").replaceChildren(header);
    for (const r of rows.slice(page * size, (page + 1) * size)) {
      const line = make("div", "", "row");
      line.append(
        make("span", names[r.kind], "tag " + r.kind),
        make("code", r.name),
        make("small", r.file),
        make("small", r.location || "—"),
      );
      $("rows").append(line);
    }
    $("prev").disabled = page === 0;
    $("next").disabled = page + 1 >= total;
    $("page").textContent = page + 1 + " / " + total;
  }
  $("query").oninput = () => draw(0);
  $("reset").onclick = () => {
    kind = "all";
    $("query").value = "";
    draw(0);
    $("query").focus();
  };
  $("next").onclick = () => {
    draw(page + 1);
    window.scrollTo(0, 0);
  };
  $("prev").onclick = () => {
    draw(page - 1);
    window.scrollTo(0, 0);
  };
  document.onkeydown = (e) => {
    if (e.key === "/" && e.target !== $("query")) {
      e.preventDefault();
      $("query").focus();
    }
  };
  draw(0);
})();
