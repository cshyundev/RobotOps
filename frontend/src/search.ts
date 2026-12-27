(() => {
  const reportLabel = (en: string, ko: string) =>
    document.documentElement.lang === "ko" ? ko : en;
  const D = __DATA__,
    N = __NEIGHBORS__;
  const omitted = __OMITTED__;
  const $ = <I extends keyof SearchTags>(id: I) =>
      document.getElementById(id) as HTMLElementTagNameMap[SearchTags[I]],
    q = $("query"),
    g = $("group"),
    box = document.querySelector("section")!,
    hero = $("focus");
  function make<K extends keyof HTMLElementTagNameMap>(
    tag: K,
    text?: string,
    cls = "",
  ) {
    const n = document.createElement(tag);
    n.textContent = text ?? "";
    n.className = cls;
    return n;
  }
  function pic(r: SearchFrame, lazy = false) {
    const img = make("img");
    if (lazy) img.loading = "lazy";
    img.src = "data:image/jpeg;base64," + r.thumb;
    img.alt = r.id + " · " + r.cam + " · #" + r.frame;
    return img;
  }
  const episodes = new Set(D.map((x) => x.id)).size;
  $("summary").textContent =
    episodes.toLocaleString() +
    reportLabel(" recordings · Reference frames ", "편 · 대표 프레임 ") +
    D.length.toLocaleString() +
    reportLabel(
      " frames. Select an image to compare recordings.",
      "장　사진을 누르면 다른 시연과 비교합니다.",
    );
  if (omitted) {
    $("partial").hidden = false;
    $("partial").textContent =
      reportLabel(
        "Partial index · See frames.json for the ",
        "일부만 색인됨 · 제외된 ",
      ) +
      omitted +
      reportLabel(
        " omitted recordings.",
        "편은 frames.json의 errors에서 확인하세요.",
      );
  }
  g.add(new Option(reportLabel("All datasets", "모든 데이터셋"), ""));
  for (const family of new Set(D.map((x) => x.family)))
    g.add(new Option(family, family));
  function address(i: number) {
    const r = D[i];
    return (
      "#" +
      encodeURIComponent(r.id) +
      "?" +
      new URLSearchParams({ frame: String(r.frame), cam: r.cam })
    );
  }
  const links = new Map(D.map((_, i) => [address(i), i]));
  function mark(hash: string, replace = false) {
    if (location.hash === hash) return;
    try {
      history[replace ? "replaceState" : "pushState"](null, "", hash);
    } catch {
      location.hash = hash;
    }
  }
  function card(i: number, score?: number) {
    const r = D[i],
      b = make("button"),
      line = make("div", "", "line");
    line.append(make("b", r.family));
    if (score !== undefined) line.append(make("span", score.toFixed(3), "num"));
    b.append(
      pic(r, true),
      line,
      make("div", r.title),
      make("small", r.cam + " · #" + r.frame),
    );
    b.title = r.id + " · " + r.title;
    b.onclick = () => choose(i);
    box.append(b);
  }
  function choose(i: number, save = true) {
    if (save) mark(address(i));
    const r = D[i],
      desc = make("div"),
      nav = make("nav");
    const series = D.map((item, k) => [item, k] as const)
      .filter(([v]) => v.id === r.id && v.cam === r.cam)
      .sort((a, b) => a[0].frame - b[0].frame)
      .map(([, k]) => k);
    const pos = series.indexOf(i);
    function jump(id: string, label: string, offset: number) {
      const b = make("button", label);
      b.id = id;
      b.disabled = series[pos + offset] === undefined;
      b.onclick = () => choose(series[pos + offset]);
      return b;
    }
    const back = make(
      "button",
      q.value || g.value
        ? reportLabel("Back to results", "검색 결과로")
        : reportLabel("Back to list", "목록으로"),
    );
    back.id = "back";
    back.onclick = () => browse();
    nav.append(
      jump("prevFrame", reportLabel("← Previous", "← 이전"), -1),
      jump("nextFrame", reportLabel("Next →", "다음 →"), 1),
      back,
    );
    desc.append(
      make(
        "b",
        reportLabel("Reference frame　", "기준 장면　") +
          (pos + 1) +
          " / " +
          series.length,
      ),
      make("h3", r.title),
      make("p", r.id + " · " + r.cam + " · #" + r.frame),
      nav,
    );
    hero.hidden = false;
    hero.replaceChildren(pic(r), desc);
    box.replaceChildren();
    $("empty").hidden = $("notice").hidden = true;
    $("resultTitle").textContent =
      reportLabel("Frames from other recordings ", "다른 시연의 장면 ") +
      N[i].length +
      reportLabel("", "개");
    $("count").textContent = N[i].length
      ? reportLabel(
          "Sorted by cosine similarity. Background and framing can affect scores.",
          "코사인 유사도순 · 배경과 구도도 점수에 영향을 줍니다.",
        )
      : reportLabel(
          "No other recordings to compare.",
          "비교할 다른 시연이 없습니다.",
        );
    for (const [k, value] of N[i]) card(k, value);
    window.scrollTo(0, 0);
  }
  function browse(save = true) {
    if (save) mark("#list", true);
    hero.hidden = true;
    hero.replaceChildren();
    box.replaceChildren();
    $("notice").hidden = true;
    const terms = q.value.trim().toLowerCase().split(/\s+/),
      ids = new Set();
    D.forEach((r, i) => {
      const text = [r.id, r.title, r.cam, r.frame].join(" ").toLowerCase();
      if (
        (!g.value || g.value === r.family) &&
        terms.every((t) => text.includes(t))
      ) {
        ids.add(r.id);
        card(i);
      }
    });
    $("resultTitle").textContent = reportLabel(
      "Reference frames",
      "대표 프레임",
    );
    $("count").textContent =
      ids.size.toLocaleString() +
      reportLabel(" recordings · ", "편 · ") +
      box.childElementCount.toLocaleString() +
      reportLabel(" frames", "장");
    $("empty").hidden = !!box.childElementCount;
  }
  function reset() {
    q.value = g.value = "";
    browse();
  }
  function restore() {
    if (!location.hash) {
      choose(Math.min(1, D.length - 1), false);
      return;
    }
    if (links.has(location.hash)) {
      choose(links.get(location.hash)!, false);
      return;
    }
    browse(false);
    if (location.hash !== "#list") {
      $("notice").hidden = false;
      $("notice").textContent = reportLabel(
        "Frame missing from index. Select one from the list.",
        "색인에 없는 장면입니다. 목록에서 다시 선택하세요.",
      );
    }
  }
  document.querySelector("form")!.onsubmit = (ev) => {
    ev.preventDefault();
    browse();
  };
  q.oninput = g.onchange = () => browse();
  $("all").onclick = reset;
  $("clearQuery").onclick = () => {
    reset();
    q.focus();
  };
  window.addEventListener("hashchange", restore);
  restore();
})();
