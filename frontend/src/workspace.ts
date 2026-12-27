// The original inspector owns decoding, clock alignment and rendering.
// Reparent its actual panels so one row drives every workspace surface.
namespace Workspace {
  type Panel = "image" | "scene" | "signal" | "checks" | "notes" | "values";
  type Tree =
    | Panel
    | { direction: "x" | "y"; ratio: number; first: Tree; second: Tree };
  interface Layout {
    name: string;
    tree: Tree;
    revision: number;
    camera?: string | null;
    signal?: string | null;
    axis: number;
    author: string;
    created: string;
  }
  interface Note {
    type: "caption" | "subtask";
    start: number;
    end: number;
    text: string;
    author: string;
  }
  interface Draft {
    revision: number;
    notes: Note[] | null;
  }
  export interface Info {
    layouts: Record<string, Layout[]>;
    draft: Draft;
    annotations: Note[];
    frames: number;
  }
  interface Dataset {
    dataset: string;
    title: string;
    version: number;
    release: string;
  }
  interface Release extends Dataset {
    artifacts?: Record<string, string>;
    digest: string;
    parents: Record<string, string>;
    episodes: Record<
      string,
      { title: string; source: string; family: string; annotations: number }
    >;
  }
  interface Index {
    repo_links: { project: string; repository: string }[];
    snapshots: {
      repository: string;
      snapshot: string;
      commit: string;
      dirty: boolean;
    }[];
    drafts: Record<string, number>;
    recent: Record<string, { episode: string; name: string | null }>;
    dataset: Dataset[];
    release: Release[];
    project: {
      project: string;
      title: string;
      goal: string;
      repositories?: string[];
    }[];
    link: { release: string; project: string; dataset: string }[];
    run: {
      run: string;
      experiment: string;
      inputs: string[];
      summary: string;
      settings: unknown;
      project: string;
      code: string;
      job: string | null;
      registered: string;
      revisions?: Record<string, unknown>;
      artifact_pins?: Record<string, string>;
      manifests: Record<string, string>;
    }[];
    report: {
      title: string;
      report: string;
      project: string;
      runs: string[];
      method: string;
      digest: string;
    }[];
  }
  interface CheckResult {
    status: string;
    changes: unknown[];
    unavailable: unknown[];
  }
  interface Manifest {
    files: Record<string, string>;
    total: number;
    spec?: { path?: string; catalog_ids: string[] };
  }
  const node = <T extends HTMLElement = HTMLElement>(q: string) =>
    document.querySelector<T>(q)!;
  const html = (s: unknown) =>
    String(s)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  const link = (to: string, title: string, cl = "") =>
    `<a href="#${html(to)}" class="${cl}">${html(title)}</a>`;
  const btn = (id: string, title: string, cl = "") =>
    `<button id="${id}" class="${cl}">${html(title)}</button>`;
  const input = (id: string, label: string, v = "") =>
    `<label>${label}<input id="${id}" value="${html(v)}"></label>`;
  const value = (id: string) => node<HTMLInputElement>("#" + id).value.trim();
  const opt = (v: string, t: string, sel = false) =>
    `<option value="${html(v)}" ${sel ? "selected" : ""}>${html(t)}</option>`;
  const chip = (s: string) => `<span class="ws-chip">${html(s)}</span>`;
  const pre = (v: unknown) => `<pre>${html(JSON.stringify(v, null, 2))}</pre>`;
  const app = el("div", undefined, "ws"),
    dialog = el("dialog", undefined, "ws-dialog");
  const notice = el("div", undefined, "ws-notice");
  let index: Index, release: Release, eid: string, info: Info, active: Layout;
  const panels: Record<Panel, HTMLElement> = {
    image: node(".cameraPanel"),
    scene: $("three"),
    signal: node(".bottom .panel"),
    checks: node(".bottom .panel:last-child"),
    notes: el("section", undefined, "panel notes"),
    values: el("section", undefined, "panel values"),
  };
  const names: Record<Panel, string> = {
    image: "카메라",
    scene: "3D 장면",
    signal: "신호",
    checks: "검증 결과",
    notes: "텍스트 주석",
    values: "관측값",
  };
  const stash = el("div"),
    deck = node(".deck"),
    caption = el("div", undefined, "ws-caption");
  let timeout = 0;
  function toast(s: string) {
    clearTimeout(timeout);
    notice.textContent = s;
    timeout = window.setTimeout(() => (notice.textContent = ""), 5000);
  }
  function fail(reason: unknown) {
    const msg = reason instanceof Error ? reason.message : String(reason);
    if (dialog.open) node(".ws-problem").textContent = msg;
    else toast(msg);
  }
  async function api<T>(action: string, body: unknown = {}): Promise<T> {
    const r = await fetch("/workspace/" + action, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-RobotOps-Workspace": "1",
        ...(remoteMachine && !action.startsWith("machine/")
          ? { "X-RobotOps-Machine": remoteMachine }
          : {}),
      },
      body: JSON.stringify(body),
    });
    const data = await r.json();
    if (!r.ok) throw Error(data.error || "Workspace request failed");
    return data;
  }
  function click(id: string, fn: () => unknown) {
    const button = node<HTMLButtonElement>("#" + id);
    button.onclick = async () => {
      button.disabled = true;
      try {
        await fn();
      } catch (err) {
        fail(err);
      } finally {
        button.disabled = false;
      }
    };
  }
  function modal(
    title: string,
    body: string,
    submit?: () => unknown,
    action = "저장",
  ) {
    stop();
    dialog.innerHTML = `<div class="ws-row"><h2>${html(title)}</h2>${btn("dismiss", "닫기")}</div>${body}<div class="ws-problem" role="alert"></div>${submit ? btn("confirm", action, "go") : ""}`;
    click("dismiss", () => dialog.close());
    if (submit) click("confirm", submit);
    if (!dialog.open) dialog.showModal();
  }
  function go(path: string) {
    if (location.hash === "#" + path) location.reload();
    else location.hash = path;
  }
  function shell(title: string, content: string, tabs = "", wide = false) {
    const section =
      location.hash === "#machines"
        ? "machines"
        : location.hash.startsWith("#project")
          ? "projects"
          : location.hash.startsWith("#artifact")
            ? "artifacts"
            : "datasets";
    app.innerHTML = `<div class="ws-side"><a class="ws-brand" href="#datasets"><span>◈</span> RobotOps</a>
 <small>${remoteMachine ? "REMOTE · " + html(remoteMachine) : "WORKSPACE"}</small>${link("projects", "▤　Projects", section === "projects" ? "chosen" : "")}${link("datasets", "▱　Datasets", section === "datasets" ? "chosen" : "")}
 ${link("artifacts", "◫　Artifacts", section === "artifacts" ? "chosen" : "")} <a href="/workspace#machines" class="${section === "machines" ? "chosen" : ""}">▣　Machines</a> <small>공용 데이터셋</small><div class="ws-shortcuts">${index.dataset.map((d) => link("data/" + d.release, d.title, d.release === release?.release ? "chosen" : "")).join("")}</div>
 <div class="ws-foot">${link("settings", "⚙　Settings")}${remoteMachine ? '<a href="/workspace">←　Local workspace</a>' : '<a href="/">↗　Episode Inspector</a>'}<small>●　${remoteMachine ? "SSH · " + html(remoteMachine) : "LOCAL WORKSPACE"}</small></div></div>
 <div class="ws-body"><div class="ws-top"><strong>${remoteMachine ? chip("SSH · " + remoteMachine) + "　" : ""}${html(title)}</strong>${tabs}</div><div class="${wide ? "ws-wide" : "ws-content"}">${content}</div></div>`;
  }
  function datasetRow(r: Release) {
    return `<a class="ws-item" href="#data/${r.release}"><div><b>${html(r.title)}</b><small>${html([...new Set(Object.values(r.episodes).map((v) => v.family))].join(" · "))}　·　시연 ${Object.keys(r.episodes).length}개</small></div>${chip(r.release)}<span>뷰어 열기　›</span></a>`;
  }
  function rel(ref: string) {
    const r = index.release.find((x) => x.release === ref);
    if (!r) throw Error("릴리스를 찾을 수 없습니다.");
    return r;
  }
  function datasets() {
    shell(
      "Datasets",
      `<div class="ws-row"><h1>공용 데이터셋</h1>${btn("catalogAdd", "카탈로그에서 등록")}${btn("compose", "＋ 릴리스 만들기", "go")}</div>
 ${index.dataset.length ? index.dataset.map((d) => datasetRow(rel(d.release))).join("") : '<div class="ws-box"><h2>첫 데이터셋을 등록하세요.</h2><p>기존 카탈로그의 시연을 선택하거나 CLI에서 로컬 경로를 지정합니다. 원본은 변경하지 않습니다.</p><code>robotctl workspace register --file dataset.json</code></div>'}`,
    );
    click("catalogAdd", async () => {
      const { episodes } = await get<{ episodes: EpisodeInfo[] }>(
        ownerPath("catalog?details=1"),
      );
      modal(
        "카탈로그에서 첫 릴리스 발행",
        input("ds", "데이터셋 ID (영문, 숫자, _ 또는 -)") +
          input("name", "이름") +
          `<label>시연 선택 · 복수 선택 가능<select multiple id="sources">${episodes.map((d) => opt(d.id, d.title + " / " + d.id)).join("")}</select></label><p>선택한 자료와 보정 파일의 전체 해시를 계산합니다. 새 파일은 해당 머신에서 add로 등록할 수 있습니다.</p>`,
        async () => {
          const r = await api<Release>("register", {
            dataset: value("ds"),
            title: value("name"),
            catalog_ids: [
              ...node<HTMLSelectElement>("#sources").selectedOptions,
            ].map((o) => o.value),
          });
          go("data/" + r.release);
        },
        "등록 및 발행",
      );
    });
    click("compose", () => compose());
  }
  interface Asset {
    artifact: string;
    name: string;
    project: string;
    run: string | null;
    experiment: string | null;
    projects: string[];
    tags: string[];
    created: string;
    version: number;
    files: number;
    bytes: number;
    type: string;
    retention: string;
    digest: string;
    repositories: Record<string, unknown>;
    metadata: unknown;
    datasets: Record<string, string>;
    inputs: Record<string, string>;
  }
  interface FileSet extends Asset {
    manifest: Record<string, { size: number; sha256: string }>;
    versions: string[];
  }
  interface Trace {
    parents: Record<string, string>;
    children: string[];
    releases: string[];
    shared: string[];
    producer: Index["run"][number] | null;
    consumers: Index["run"];
  }
  interface Preview {
    kind: string;
    text?: string;
    truncated?: boolean;
    src?: string;
    points?: Vec3[];
    message?: string;
  }
  const assetApi = <T>(action: string, body: unknown = {}) =>
    api<T>("artifact/" + action, body);
  async function assets(project?: string) {
    const found: Asset[] = [];
    for (;;) {
      const batch = await assetApi<{ items: Asset[]; total: number }>(
        "search",
        { project, offset: found.length, limit: 500 },
      );
      found.push(...batch.items);
      if (!batch.items.length || found.length >= batch.total) return found;
    }
  }
  function bytes(n: number) {
    const idx = Math.min(
      4,
      Math.floor(Math.log(Math.max(n, 1)) / Math.log(1024)),
    );
    return (
      (n / 1024 ** idx).toLocaleString("en-US", { maximumFractionDigits: 1 }) +
      " " +
      ["B", "KiB", "MiB", "GiB", "TiB"][idx]
    );
  }
  function assetRows(items: Asset[], project?: string) {
    return items
      .map(
        (a) =>
          `<a class="ws-item asset-row" href="#project/${project || a.project}/artifacts/${a.artifact}"><div><b>${html(a.name)}</b> ${chip("v" + a.version)}<small>${html([a.project, a.experiment, a.run].filter(Boolean).join("  /  "))}　·　${html(a.created.slice(0, 10))}</small></div><div class="asset-type">${html(a.type)}<small>${html(a.tags.map((t) => "#" + t).join(" "))}</small></div><div class="asset-size">${bytes(a.bytes)}<small>${a.files} files</small></div><span>›</span></a>`,
      )
      .join("");
  }
  const assetOptions = (items: Asset[]) =>
    items
      .map((a) =>
        opt(a.artifact, a.project + " / " + a.name + " v" + a.version),
      )
      .join("");
  function badgeList(ids: string[], items: Asset[], project?: string) {
    return (
      ids
        .map((id) => {
          const a = items.find((x) => x.artifact === id);
          return link(
            "project/" +
              (project && a?.projects.includes(project)
                ? project
                : a?.project || "") +
              "/artifacts/" +
              id,
            a ? a.name + " v" + a.version : id,
            "ws-chip",
          );
        })
        .join(" ") || "—"
    );
  }
  async function globalResults() {
    const [items, usage, gc] = await Promise.all([
      assets(),
      assetApi<{
        logical_bytes: number;
        unique_bytes: number;
        deduplicated_bytes: number;
      }>("usage"),
      assetApi<{ candidates: string[]; reclaimable_bytes: number }>("gc"),
    ]);
    const filter = (id: string, label: string, values: string[]) =>
      `<select id="${id}" aria-label="${label}">${opt("", label)}${[
        ...new Set(values),
      ]
        .sort()
        .map((x) => opt(x, x))
        .join("")}</select>`;
    shell(
      "Artifacts",
      `<h1>전체 결과물</h1><div class="ws-box asset-usage">${[
        ["아티팩트", items.length],
        ["논리 용량", bytes(usage.logical_bytes)],
        ["고유 파일 용량", bytes(usage.unique_bytes)],
        ["중복 제거", bytes(usage.deduplicated_bytes)],
      ]
        .map(([l, n]) => `<div><small>${l}</small><b>${n}</b></div>`)
        .join("")}</div>
    <div class="ws-tools asset-filters"><input id="artifactQuery" placeholder="이름, 실행 ID, 태그, 메타데이터 검색">${filter(
      "assetProject",
      "모든 프로젝트",
      items.flatMap((a) => a.projects),
    )}${filter(
      "assetKind",
      "모든 유형",
      items.map((a) => a.type),
    )}${filter(
      "assetRepo",
      "모든 저장소",
      items.flatMap((a) => Object.keys(a.repositories)),
    )}</div>
    <p id="assetCount"></p><div id="results"></div>
    <details class="ws-box"><summary>정리 후보　${gc.candidates.length}개 · ${bytes(gc.reclaimable_bytes)}</summary><p>참조되지 않은 임시·캐시 항목만 계산합니다. 파일은 삭제하지 않습니다.</p>${badgeList(gc.candidates, items)}</details>`,
    );
    const refresh = () => {
      const project = value("assetProject"),
        type = value("assetKind"),
        repo = value("assetRepo"),
        q = value("artifactQuery").toLowerCase();
      const selected = items.filter(
        (a) =>
          (!project || a.projects.includes(project)) &&
          (!type || a.type === type) &&
          (!repo || Object.hasOwn(a.repositories, repo)) &&
          JSON.stringify(a).toLowerCase().includes(q),
      );
      node("#assetCount").textContent = "결과 " + selected.length + "개";
      node("#results").innerHTML =
        assetRows(selected, project) ||
        "<p>일치하는 결과물이 없습니다. 프로젝트에서 실행을 기록한 후 robotctl artifact begin으로 결과를 추가하세요.</p>";
    };
    for (const key of [
      "assetProject",
      "assetKind",
      "assetRepo",
      "artifactQuery",
    ])
      node("#" + key).oninput = refresh;
    refresh();
  }
  function plotCloud(box: HTMLElement, rows: Vec3[]) {
    if (!rows.length) {
      box.textContent = "점이 없습니다.";
      return;
    }
    const cloud = new THREE.Scene(),
      camera = new THREE.PerspectiveCamera(45, 1, 0.01, 100);
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setClearColor(0x11161c);
    const g = new THREE.BufferGeometry();
    g.setAttribute(
      "position",
      new THREE.Float32BufferAttribute(rows.flat(), 3),
    );
    g.center();
    g.computeBoundingSphere();
    const radius = g.boundingSphere?.radius || 1;
    g.scale(1 / radius, 1 / radius, 1 / radius);
    const dots = new THREE.Points(
      g,
      new THREE.PointsMaterial({ color: 0x70ddcb, size: 0.014 }),
    );
    cloud.add(dots);
    const canvas = renderer.domElement;
    camera.position.z = 2.8;
    box.replaceChildren(canvas);
    function draw() {
      renderer.render(cloud, camera);
    }
    const obs = new ResizeObserver(() => {
      if (!canvas.isConnected) {
        obs.disconnect();
        g.dispose();
        dots.material.dispose();
        renderer.dispose();
        return;
      }
      const w = box.clientWidth,
        h = 340;
      if (!w) return;
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      draw();
    });
    obs.observe(canvas);
    canvas.onpointerdown = (ev) => canvas.setPointerCapture(ev.pointerId);
    canvas.onpointermove = (ev) => {
      if (canvas.hasPointerCapture(ev.pointerId)) {
        dots.rotation.y += ev.movementX * 0.01;
        dots.rotation.x += ev.movementY * 0.01;
        draw();
      }
    };
    canvas.onwheel = (ev) => {
      ev.preventDefault();
      camera.position.z = Math.min(
        12,
        Math.max(1.1, camera.position.z + ev.deltaY * 0.006),
      );
      draw();
    };
  }
  function projectTabs(project: string, tab: string) {
    return [
      ["home", "개요"],
      ["inputs", "릴리스"],
      ["runs", "실험 · 실행"],
      ["artifacts", "결과물"],
      ["reports", "Reports"],
    ]
      .map(([k, s]) =>
        link("project/" + project + "/" + k, s, tab === k ? "selected" : ""),
      )
      .join("");
  }
  async function detail(id: string, context?: string) {
    const [a, trace, all] = await Promise.all([
      assetApi<FileSet>("inspect", { artifact: id }),
      assetApi<Trace>("lineage", { artifact: id }),
      assets(),
    ]);
    const project =
      index.project.find((p) => p.project === context)?.project || a.project;
    const runLink = (run: Index["run"][number]) =>
      link(
        "project/" + run.project + "/runs/" + run.run,
        [run.project, run.experiment, run.run].join(" / "),
      );
    const refs = (keys: string[]) =>
      keys.map((ref) => link("lineage/" + ref, ref, "ws-chip")).join(" ") ||
      "—";
    const files = Object.entries(a.manifest);
    shell(
      index.project.find((p) => p.project === project)?.title || project,
      `<div class="ws-row"><h1>${html(a.name)} ${chip("v" + a.version)}</h1>${btn("shareAsset", "프로젝트에 공유")}${btn("checkAsset", "무결성 검사")}</div>
    <p>${html(a.type)}　·　${bytes(a.bytes)}　·　${html(a.retention)}　·　${html(a.created)}　<span id="assetStatus"></span></p>
    <div class="ws-box"><h2>생성 경로</h2><p>${trace.producer ? runLink(trace.producer) : link("project/" + a.project + "/artifacts", a.project)}　${html(trace.producer?.summary || "")}</p>
    <p>입력 릴리스　${refs(Object.keys(a.datasets))}</p><p>입력 결과물　${badgeList(Object.keys(trace.parents), all, project)}</p>
    <p>사용 실행　${trace.consumers.map(runLink).join(" · ") || "—"}</p><p>사용 릴리스　${refs(trace.releases)}</p><p>파생 결과물　${badgeList(trace.children, all, project)}</p>
    <p>공유 프로젝트　${trace.shared.map((p) => link("project/" + p + "/artifacts", p)).join(" · ") || "—"}</p></div>
    <div class="ws-box"><div class="ws-row"><h2>파일 ${a.files}개</h2><select id="filePick">${files.map(([name, info]) => opt(name, name + " · " + bytes(info.size))).join("")}</select></div><div id="assetPreview"></div><code id="fileSha"></code></div>
    <details class="ws-box"><summary>메타데이터 · 코드 · SHA-256</summary>${pre({ id, digest: a.digest, tags: a.tags, metadata: a.metadata, repositories: a.repositories, inputs: a.inputs, datasets: a.datasets })}</details>
    <div class="ws-box"><h2>버전 이력</h2>${badgeList(a.versions, all, project)}</div>`,
      projectTabs(project, "artifacts"),
    );
    click("shareAsset", () => {
      const targets = index.project.filter(
        (p) => p.project !== a.project && !trace.shared.includes(p.project),
      );
      if (!targets.length) {
        toast("추가로 공유할 프로젝트가 없습니다.");
        return;
      }
      modal(
        "결과물 공유",
        `<p>${html(a.name)} v${a.version}을 참조로 연결합니다. 생성 실행과 파일은 유지됩니다.</p><select id="shareTarget">${targets.map((p) => opt(p.project, p.title)).join("")}</select>`,
        async () => {
          const target = value("shareTarget");
          await assetApi("share", { artifact: id, project: target });
          go("project/" + target + "/artifacts/" + id);
        },
        "검증 후 공유",
      );
    });
    click("checkAsset", async () => {
      const v = await assetApi<{ status: string; failed: string[] }>("verify", {
        artifact: id,
      });
      node("#assetStatus").textContent =
        v.status === "match"
          ? "✓ 전체 파일 일치"
          : "불일치 · " + v.failed.join(", ");
    });
    const select = node<HTMLSelectElement>("#filePick"),
      box = node("#assetPreview");
    async function preview() {
      const file = select.value;
      node("#fileSha").textContent = "SHA-256  " + a.manifest[file].sha256;
      box.textContent = "확인 중…";
      try {
        const v = await assetApi<Preview>("preview", { artifact: id, file });
        if (select.value !== file) return;
        if (v.kind === "points" && v.points) plotCloud(box, v.points);
        else if (v.kind === "image" || v.kind === "video") {
          const media = el(v.kind === "image" ? "img" : "video");
          if (media instanceof HTMLVideoElement) media.controls = true;
          media.src = v.src || "";
          box.replaceChildren(media);
        } else if (v.kind === "text")
          box.replaceChildren(
            el("pre", (v.text || "") + (v.truncated ? "\n…" : "")),
          );
        else box.textContent = v.message || "미리보기 없음";
      } catch (err) {
        if (select.value === file) box.textContent = String(err);
      }
    }
    select.onchange = () => void preview();
    await preview();
  }

  async function projectPage(id?: string, tab = "home", focus?: string) {
    const p = index.project.find((x) => x.project === id);
    if (!p) {
      shell(
        "Projects",
        `<div class="ws-row"><h1>프로젝트</h1>${btn("create", "＋ 프로젝트", "go")}</div>${index.project.map((v) => `<a class="ws-item" href="#project/${v.project}"><div><b>${html(v.title)}</b><small>${html(v.goal)}</small></div>${chip(index.run.filter((x) => x.project === v.project).length + " runs")}　›</a>`).join("") || "<p>이름과 연구 목표로 시작하세요.</p>"}`,
      );
      click("create", () =>
        modal(
          "프로젝트 만들기",
          input("pid", "ID") +
            input("name", "이름") +
            input("goal", "연구 목표") +
            input("repos", "저장소 경로 또는 URL (쉼표로 구분)"),
          async () => {
            let project = value("pid");
            await api("project", {
              project,
              title: value("name"),
              goal: value("goal"),
              repositories: value("repos")
                .split(",")
                .map((v) => v.trim())
                .filter(Boolean),
            });
            go("project/" + project);
          },
        ),
      );
      return;
    }
    if (tab === "artifacts" && focus) return detail(focus, p.project);
    const project = p.project,
      links = index.link.filter((x) => x.project === project),
      reports = index.report.filter((x) => x.project === project),
      runs = index.run.filter((x) => x.project === project);
    const results = await assets(project);
    const repos = index.repo_links
      .filter((r) => r.project === project)
      .map((r) => r.repository);
    const snapshots = index.snapshots.filter((s) =>
      repos.includes(s.repository),
    );
    const tabs = projectTabs(project, tab);
    const records = runs
      .map(
        (x) =>
          `<details class="ws-box run-evidence" id="run-${x.run}" ${x.run === focus ? "open" : ""}><summary>${html(x.experiment)}　${chip(x.run)} <span class="run-count">결과물 ${results.filter((a) => a.project === project && a.run === x.run).length}개</span></summary><p>${html(x.summary)}</p>${x.inputs.map((ref) => link("data/" + ref, ref) + "　" + link("lineage/" + ref, "리니지")).join("　")}<p>등록 시 확인 · ${html(x.registered)}</p><p>입력 결과물　${badgeList(Object.keys(x.artifact_pins || {}), results, project)}</p>${assetRows(
            results.filter((a) => a.project === project && a.run === x.run),
            project,
          )}${x.job ? btn("receipt-" + x.run, "작업 이력 검증 · " + x.job) : ""}<details><summary>코드와 설정</summary>${pre({ code: x.code, revisions: x.revisions, settings: x.settings, job: x.job, manifests: x.manifests })}</details></details>`,
      )
      .join("");
    const inputs = links.map((x) => datasetRow(rel(x.release))).join("");
    const reportCards = reports
      .map(
        (x) =>
          `<details class="ws-box"><summary>${html(x.title)}</summary><p>${html(x.method)}　·　${x.runs.map((r) => link("project/" + project + "/runs/" + r, r)).join(", ")}</p><p>연결 실행의 입출력　${badgeList([...new Set([...results.filter((a) => a.project === project && a.run && x.runs.includes(a.run)).map((a) => a.artifact), ...runs.filter((r) => x.runs.includes(r.run)).flatMap((r) => Object.keys(r.artifact_pins || {}))])], results, project)}</p><code>SHA-256　${html(x.digest)}</code>
 <p>${[...new Set(runs.filter((r) => x.runs.includes(r.run)).flatMap((r) => r.inputs))].map((ref) => link("data/" + ref, ref) + "　" + link("lineage/" + ref, "리니지") + ` <span data-evidence="${ref}">검증 전</span>`).join("　")}</p><iframe loading="lazy" sandbox="allow-scripts" title="Report" src="${html(ownerPath("/workspace-report?project=" + project + "&report=" + x.report))}"></iframe></details>`,
      )
      .join("");
    shell(
      p.title,
      `<p>${html(p.goal)}</p>${repos.map(chip).join("")}${p.repositories?.map((r) => `<code>${html(r)}</code>`).join(" ") || ""}${tab === "home" || tab === "inputs" ? '<div class="ws-row"><h2>연결된 릴리스</h2>' + btn("link", "연결 관리") + "</div>" + inputs : ""}
 ${tab === "home" || tab === "runs" ? '<div class="ws-row"><h2>실험 기록</h2>' + btn("addRun", "기존 실행 등록") + "</div>" + (records || "<p>외부 실행을 입력 릴리스에 연결하세요.</p>") : ""}
 ${tab === "home" || tab === "artifacts" ? `<div class="ws-row"><h2>${tab === "home" ? "최근 결과물" : "프로젝트 결과물"} · ${results.length}</h2>${tab === "home" ? link("project/" + project + "/artifacts", "전체 보기 ›") : ""}</div>${assetRows(tab === "home" ? results.slice(0, 4) : results, project) || "<p>등록된 결과물이 없습니다. Operations의 artifact 도구에서 새 결과를 등록하세요.</p>"}` : ""}
 ${tab === "home" || tab === "reports" ? "<h2>프로젝트 리포트</h2>" + (reportCards || "<p>robotctl workspace report로 HTML을 등록하세요.</p>") : ""}`,
      tabs,
    );
    if (focus)
      document
        .getElementById("run-" + focus)
        ?.scrollIntoView({ block: "nearest" });
    if (tab === "home" || tab === "runs")
      for (const run of runs) {
        if (!run.job) continue;
        click("receipt-" + run.run, async () => {
          const proof = await api<{
            receipt_id: string;
            files: number;
            bytes: number;
            runs: { project: string; run: string; pinned: boolean }[];
          }>("job-lineage", { job: run.job });
          const pin = proof.runs.find(
            (r) => r.project === project && r.run === run.run,
          );
          modal(
            "작업 이력 · " + run.job,
            `<p>${pin?.pinned ? "등록 시점의 영수증과 일치" : "현재 작업 검증 완료 · 등록 시점의 영수증 없음"} · ${proof.files}개 파일 · ${bytes(proof.bytes)}</p>${pre(proof)}`,
          );
        });
      }
    const evidence = new Map<string, Promise<CheckResult>>();
    for (const item of app.querySelectorAll<HTMLElement>("[data-evidence]")) {
      const ref = item.dataset.evidence!;
      item.closest("details")!.addEventListener("toggle", async () => {
        if (!item.closest("details")!.open) return;
        item.textContent = "원본 확인 중…";
        try {
          if (!evidence.has(ref))
            evidence.set(
              ref,
              api<CheckResult>("verify", { release: ref }).finally(() =>
                evidence.delete(ref),
              ),
            );
          const v = await evidence.get(ref)!;
          item.textContent =
            v.status === "match" ? "✓ 원본 일치" : "⚠ 과거 기록 · " + v.status;
        } catch {
          item.textContent = "⚠ 원본 미확인";
        }
      });
    }
    if (tab === "inputs" || tab === "home")
      click("link", () =>
        modal(
          "입력 릴리스 연결",
          `<select id="pick">${index.release.map((x) => opt(x.release, x.title + " · " + x.release)).join("")}</select><p>같은 데이터셋의 기본 연결만 바뀝니다. 이미 등록한 실행의 입력은 유지합니다.</p>`,
          async () => {
            const r = rel(value("pick"));
            await api("link", {
              project,
              release: r.release,
              previous: links.find((x) => x.dataset === r.dataset)?.release,
            });
            location.reload();
          },
          "연결 확인",
        ),
      );
    if (tab === "runs" || tab === "home")
      click("addRun", () =>
        modal(
          "실행 기록 등록",
          input("study", "실험") +
            input("run", "실행 ID") +
            input("runJob", "연결할 작업 ID (선택)") +
            input("code", "코드 버전") +
            input("summary", "결과 요약") +
            input("params", "설정 JSON", "{}") +
            `<label>입력 결과물<select multiple id="runAssets">${assetOptions(results)}</select></label><label>저장소 상태<select multiple id="runSnapshots">${snapshots.map((s) => opt(s.snapshot, s.repository + " · " + s.commit.slice(0, 9) + (s.dirty ? " · dirty" : ""))).join("")}</select></label><label>사용한 입력<select multiple id="inputs">${links.map((l) => opt(l.release, l.release, true)).join("")}</select></label><p>등록 시점의 원본을 검사합니다. 실험 실행은 요청하지 않습니다.</p>`,
          async () => {
            await api("run", {
              project,
              experiment: value("study"),
              job: value("runJob") || null,
              run: value("run"),
              summary: value("summary"),
              settings: JSON.parse(value("params")),
              code: value("code"),
              artifacts: [
                ...node<HTMLSelectElement>("#runAssets").selectedOptions,
              ].map((o) => o.value),
              snapshots: [
                ...node<HTMLSelectElement>("#runSnapshots").selectedOptions,
              ].map((o) => o.value),
              inputs: [
                ...node<HTMLSelectElement>("#inputs").selectedOptions,
              ].map((o) => o.value),
            });
            location.reload();
          },
        ),
      );
  }
  const selection = () => ({ release: release.release, episode: eid });
  const tabs = (l: boolean) =>
    link("data/" + release.release + "/" + eid, "뷰어", l ? "" : "selected") +
    link(
      "lineage/" + release.release + "/" + eid,
      "리니지",
      l ? "selected" : "",
    );
  async function lineage() {
    const r = release,
      ref = r.release;
    shell(r.title, "<p>파일별 해시 확인 중…</p>", tabs(true));
    const m = await api<Manifest>("manifest", { release: ref });
    const parents = Object.keys(r.parents);
    const children = index.release.filter((x) => Object.hasOwn(x.parents, ref));
    const linked = index.link.filter((x) => x.release === ref),
      used = index.run.filter((x) => x.inputs.includes(ref));
    const siblings = index.release.filter((x) => x.dataset === r.dataset);
    const related = Object.keys(r.artifacts || {});
    const pins = related.length ? badgeList(related, await assets()) : "—";
    const verifier = await api<CheckResult>("verify", { release: ref });
    const refs = (rows: Release[]) =>
      rows
        .map((x) => link("lineage/" + x.release, x.release, "ws-chip"))
        .join(" ") || "—";
    shell(
      r.title,
      `<div class="ws-row"><h1>${ref}</h1>${btn("compose", "＋ 조합 · 주석 발행", "go")}${m.spec ? btn("refresh", "원본 새 버전 발행") : ""}</div>
 <div class="ws-box"><h2>${verifier.status === "match" ? "✓ 원본 일치" : "원본 확인 필요 · " + verifier.status}</h2><p>${html(m.spec?.path || m.spec?.catalog_ids.join(", ") || "파생 릴리스")} </p><code>SHA-256　${r.digest}</code>
 ${verifier.status === "match" ? "" : pre(verifier)}
 ${m.total ? `<details><summary>경로별 SHA-256 · ${m.total}개</summary><div id="hashes">${pre(m.files)}</div>${m.total > 100 ? btn("more", "다음 100개") : ""}</details>` : ""}</div>
 <div class="ws-box"><h2>리니지</h2><p>결과물　${pins}</p><p>입력　${refs(parents.map(rel))}</p><p>파생　${refs(children)}</p><p>전체 버전　${refs(siblings)}</p>
 <p>사용 프로젝트　${linked.map((l) => link("project/" + l.project, l.project)).join(" · ") || "—"}</p>
 <p>기존 실행　${used.map((x) => link("project/" + x.project + "/runs", x.project + " / " + x.run)).join(" · ") || "—"}</p></div>
 <h2>에피소드</h2>${Object.entries(r.episodes)
   .map(([id, d]) =>
     link(
       "data/" + ref + "/" + id,
       d.title + "　·　주석 " + d.annotations + "개",
       "ws-item",
     ),
   )
   .join("")}`,
      tabs(true),
    );
    if (m.total > 100) {
      let offset = 100;
      click("more", async () => {
        const part = await api<Manifest>("manifest", { release: ref, offset });
        node("#hashes").insertAdjacentHTML("beforeend", pre(part.files));
        offset += 100;
        node("#more").hidden = offset >= m.total;
      });
    }
    if (m.spec)
      click("refresh", () =>
        modal(
          "원본 전체 재검사",
          "<p>새 버전을 발행합니다. 프로젝트 연결은 바뀌지 않습니다.</p>",
          async () => {
            const next = await api<Release>("refresh", {
              dataset: r.dataset,
              previous: Math.max(...siblings.map((x) => x.version)),
            });
            go("lineage/" + next.release);
          },
          "발행",
        ),
      );
    click("compose", () => compose(r));
  }

  async function compose(from?: Release) {
    const fresh = await api<Index>("list");
    const available = await assets();
    const derived = from && Object.keys(from.parents).length > 0;
    modal(
      "릴리스 만들기",
      input("ds", "대상 데이터셋 ID", derived ? from.dataset : "") +
        input("name", "제목", derived ? from.title : "") +
        `<label>참조할 결과물 (선택)<select multiple id="releaseAssets">${assetOptions(available)}</select></label><p>입력 버전을 선택하세요. 체크한 초안은 발행 후 기존 화면에서 닫힙니다. 원본과 과거 버전은 유지됩니다.</p>${fresh.release
          .map((r) => {
            const drafts = Object.keys(r.episodes).filter(
              (id) => fresh.drafts[r.release + "/" + id],
            );
            return `<div class="ws-box"><label class="inline"><input type="checkbox" name="parent" value="${r.release}" ${from?.release === r.release ? "checked" : ""}>${html(r.title)} · ${r.release}</label>
 ${drafts.map((id) => `<label class="inline"><input type="checkbox" name="draft" value="${r.release}/${id}" ${from?.release === r.release ? "checked" : ""}>초안 v${fresh.drafts[r.release + "/" + id]} · ${html(r.episodes[id].title)}</label>`).join("")}</div>`;
          })
          .join("")}`,
      async () => {
        const checked = (name: string) =>
          Array.from(
            dialog.querySelectorAll<HTMLInputElement>(`[name=${name}]:checked`),
            (x) => x.value,
          );
        const parents = checked("parent"),
          dataset = value("ds");
        if (!parents.length) throw Error("입력을 선택하세요.");
        const drafts: Record<string, number> = {};
        for (const chosen of checked("draft")) {
          const [ref, id] = chosen.split("/");
          if (!parents.includes(ref))
            throw Error("초안이 속한 입력 버전을 선택하세요.");
          drafts[id] = fresh.drafts[chosen];
        }
        const old = fresh.dataset.find((d) => d.dataset === dataset);
        if (old && old.dataset !== from?.dataset)
          throw Error("기존 조합은 해당 데이터셋에서 새 버전을 발행하세요.");
        const result = await api<Release>("derive", {
          dataset,
          title: value("name"),
          parents,
          drafts,
          artifacts: [
            ...node<HTMLSelectElement>("#releaseAssets").selectedOptions,
          ].map((o) => o.value),
          previous: old?.version ?? 0,
        });
        go("data/" + result.release);
      },
      "릴리스 발행",
    );
  }
  function notes() {
    return info.draft.notes ?? info.annotations;
  }
  const kind = (v: string) => (v === "caption" ? "캡션" : "서브태스크");
  let filter = "all";
  async function saveNotes(list: Note[] | null) {
    info.draft = await api<Draft>("draft", {
      ...selection(),
      notes: list,
      previous: info.draft.revision,
    });
    dialog.close();
    filter = "all";
    renderNotes();
    follow();
  }
  function editNote(id = -1) {
    const n = notes()[id] ?? { start: i, end: i, type: "subtask", text: "" };
    modal(
      id < 0 ? "주석 추가" : "주석 편집",
      `<label>유형<select id="nt">${opt("subtask", "서브태스크") + opt("caption", "캡션", n.type === "caption")}</select></label>${input("begin", "시작 행", String(n.start)) + input("last", "마지막 행 (포함)", String(n.end))}<label>내용<textarea id="words" maxlength="4096">${html(n.text)}</textarea></label>${id < 0 ? "" : btn("deleteNote", "초안에서 삭제")}`,
      async () => {
        if (!/^\d+$/.test(value("begin")) || !/^\d+$/.test(value("last")))
          throw Error("행 번호는 0 이상의 정수입니다.");
        const note: Note = {
          type: value("nt") === "caption" ? "caption" : "subtask",
          start: +value("begin"),
          end: +value("last"),
          text: value("words"),
          author: "local",
        };
        const next = [...notes()];
        if (id < 0) next.push(note);
        else next[id] = note;
        await saveNotes(next);
        setFrame(note.start);
      },
      "초안에 저장",
    );
    if (id >= 0)
      click("deleteNote", () => saveNotes(notes().filter((_, j) => j !== id)));
  }
  function renderNotes() {
    const visible = notes()
      .map((item, id) => ({ item, id }))
      .sort((a, b) => a.item.start - b.item.start)
      .filter((x) => filter === "all" || x.item.type === filter);
    panels.notes.innerHTML = `<div class="ws-tools"><select id="noteType">${opt("all", "전체 주석") + opt("subtask", "서브태스크") + opt("caption", "캡션")}</select>${btn("addNote", "＋ 추가")}</div>
 <div class="ws-lines">${visible.map(({ item, id }) => `<div class="ws-entry ${item.type}" data-note="${id}"><button id="jump${id}"><small>${kind(item.type)}　#${item.start} – ${item.end}</small>${html(item.text)}</button>${btn("edit" + id, "편집")}</div>`).join("") || "<p>이 구간에 필요한 주석을 추가하세요.</p>"}</div>
 <div class="ws-tools"><small>${info.draft.notes ? "초안 v" + info.draft.revision : "발행본"}</small>${info.draft.notes ? btn("discard", "폐기") : ""}${btn("publish", "릴리스 만들기")}</div>`;
    const selector = node<HTMLSelectElement>("#noteType");
    selector.value = filter;
    selector.onchange = () => {
      filter = selector.value;
      renderNotes();
      follow();
    };
    visible.forEach(({ item, id }) => {
      click("jump" + id, () => {
        stop();
        setFrame(item.start);
      });
      click("edit" + id, () => editNote(id));
    });
    click("addNote", () => editNote());
    if (info.draft.notes)
      click("discard", () =>
        modal(
          "초안을 폐기할까요?",
          "<p>발행 당시의 주석으로 돌아갑니다.</p>",
          () => saveNotes(null),
          "폐기",
        ),
      );
    click("publish", () => compose(release));
    node("#noteTrack").innerHTML = notes()
      .map(
        (x, j) =>
          `<button id="mark${j}" title="${html(x.text)}" class="${x.type}" style="left:${(100 * x.start) / info.frames}%;width:${(100 * (x.end - x.start + 1)) / info.frames}%"></button>`,
      )
      .join("");
    notes().forEach((x, j) =>
      click("mark" + j, () => {
        stop();
        setFrame(x.start);
      }),
    );
  }
  function follow() {
    if (!e || !info) return;
    const sub = notes()
      .filter((x) => x.type === "subtask" && x.start <= i && i <= x.end)
      .map((x) => x.text);
    $("sub").textContent =
      [
        ...sub,
        ...e.checks
          .filter((x) => x.frames.includes(i))
          .map((x) => "⚠ " + x.key),
      ].join(" · ") || "Frame " + i + " / " + e.clock;
    const hit = (x: Note) => x.start <= i && x.end >= i;
    panels.notes.querySelectorAll<HTMLElement>("[data-note]").forEach((row) => {
      const on = hit(notes()[Number(row.dataset.note)]);
      if (on && !row.classList.contains("live") && row.offsetHeight)
        row.scrollIntoView({ block: "nearest" });
      row.classList.toggle("live", on);
    });
    const row = Number($("photos").dataset.frame);
    caption.textContent = notes()
      .filter((x) => x.type === "caption" && x.start <= row && x.end >= row)
      .map((x) => x.text)
      .join(" · ");
    if (panels.values.isConnected && !stash.contains(panels.values))
      panels.values.innerHTML = Object.keys(e.signals)
        .map(
          (k) =>
            `<div><small>${html(k)}</small>${html(rowText(k, i, 6))}</div>`,
        )
        .join("");
  }
  const paneKeys = Object.keys(names) as Panel[];
  const leaves = (t: Tree): Panel[] =>
    typeof t === "string" ? [t] : [...leaves(t.first), ...leaves(t.second)];
  const split = (
    first: Tree,
    second: Tree,
    direction: "x" | "y" = "x",
    ratio = 0.5,
  ): Tree => ({ first, second, direction, ratio });
  function substitute(t: Tree, p: Panel, replace: Tree | null): Tree | null {
    if (typeof t === "string") return t === p ? replace : t;
    let first = substitute(t.first, p, replace),
      second = substitute(t.second, p, replace);
    return first && second ? { ...t, first, second } : first || second;
  }
  function dock(src: Panel, target: Panel, zone: string) {
    if (src === target) return;
    function swap(t: Tree): Tree {
      if (typeof t === "string")
        return t === src ? target : t === target ? src : t;
      return { ...t, first: swap(t.first), second: swap(t.second) };
    }
    if (zone === "center") return commit(swap(active.tree));
    const rest = substitute(active.tree, src, null)!;
    const dir = zone === "top" || zone === "bottom" ? "y" : "x";
    return commit(
      substitute(
        rest,
        target,
        zone === "left" || zone === "top"
          ? split(src, target, dir)
          : split(target, src, dir),
      )!,
    );
  }
  function defaultLayout(): Layout {
    const ep = current();
    const image = ep.cameras.length > 0,
      scene = !!(
        ep.cloud ||
        Object.keys(ep.paths).length ||
        ep.calibration.items.length ||
        ep.robot
      );
    let left: Tree = scene ? "scene" : image ? "image" : "values";
    if (Object.keys(ep.signals).length) left = split(left, "signal", "y", 0.65);
    const right: Tree =
      scene && image ? split("image", "notes", "y", 0.55) : "notes";
    return {
      tree: split(left, right, "x", 0.59),
      revision: 0,
      name: "기본 보기",
      axis: 0,
      author: "RobotOps",
      created: "",
    };
  }
  let writing = false,
    expanded: Panel | null = null;
  const pref = () =>
    "robotops:" +
    (remoteMachine ? remoteMachine + ":" : "") +
    release.release +
    "/" +
    eid;
  async function commit(tree: Tree, name = active.name, settings = active) {
    if (writing) {
      toast("저장 중입니다. 완료 후 다시 시도하세요.");
      return;
    }
    const revision = name === active.name ? active.revision : 0;
    if (
      name === active.name &&
      revision !== info.layouts[active.name].at(-1)!.revision
    ) {
      toast("과거 구성은 새 이름으로 저장하세요.");
      paint();
      return;
    }
    writing = true;
    const status = node("#saved");
    status.textContent = "저장 중…";
    try {
      const next = await api<Layout>("layout", {
        ...selection(),
        name,
        previous: revision,
        tree,
        camera: settings.camera ?? null,
        signal: settings.signal ?? null,
        axis: settings.axis,
        author: "local",
      });
      if (!Object.hasOwn(info.layouts, name))
        Object.defineProperty(info.layouts, name, {
          value: [],
          enumerable: true,
        });
      info.layouts[name].push(next);
      dialog.close();
      use(next);
    } catch (err) {
      status.textContent = "저장 실패";
      paint();
      fail(err);
    } finally {
      writing = false;
    }
  }
  function use(l: Layout) {
    active = l;
    expanded = null;
    const recent = index.recent[release.release],
      name = l.revision ? l.name : null;
    if (recent?.episode !== eid || recent.name !== name) {
      index.recent[release.release] = { episode: eid, name };
      void api("select", { ...selection(), name }).catch(fail);
    }
    if (current().cameras.length) {
      $("camera").value = l.camera || $("camera").options[0].value;
      cameras();
      if (scene && lenses.length) lensOptions();
    }
    if ($("channel").options.length) {
      const signal = l.signal?.startsWith("capture_ts_ns.")
        ? l.signal + " Δs"
        : l.signal;
      if (signal && !Object.hasOwn(current().signals, signal))
        throw Error("요청한 신호가 없습니다.");
      $("channel").value = signal || $("channel").options[0].value;
      dims();
      $("dim").value = String(l.axis);
      plotData();
    }
    controls();
    paint();
    setFrame(i);
  }
  function controls() {
    const toolbar = node("#workspaceTools");
    toolbar.innerHTML = `<select id="episodePick" aria-label="에피소드">${Object.entries(
      release.episodes,
    )
      .map(([id, v]) => opt(id, v.title, id === eid))
      .join("")}</select>
 <select id="layoutPick" aria-label="화면 구성">${Object.keys(info.layouts)
   .map((k) => opt(k, k, k === active.name))
   .join(
     "",
   )}</select>${btn("clone", "＋ 새 구성")}${btn("past", "이력 v" + active.revision)}
 <span id="saved">${active.revision ? "✓ 저장됨" : "자동 배치"}</span><span class="space"></span>${btn("derive", "릴리스 만들기")}${btn("addPanel", "＋ 패널 추가", "go")}`;
    node("#episodePick").onchange = () =>
      go("data/" + release.release + "/" + value("episodePick"));
    node("#layoutPick").onchange = () =>
      use(info.layouts[value("layoutPick")].at(-1)!);
    click("clone", () =>
      modal("새 화면 구성", input("viewName", "이름"), () =>
        commit(active.tree, value("viewName")),
      ),
    );
    click("past", () => {
      const versions = info.layouts[active.name];
      modal(
        "화면 구성 이력",
        versions
          .slice()
          .reverse()
          .map(
            (l) =>
              `<div class="ws-row">${chip("v" + l.revision)} ${html(l.author)} ${html(l.created.slice(0, 16))}${btn("restore" + l.revision, "이 배치로 복원")}</div>`,
          )
          .join("") + pre(active),
      );
      versions.forEach((l) =>
        click("restore" + l.revision, () => commit(l.tree, active.name, l)),
      );
    });
    click("derive", () => compose(release));
    click("addPanel", () => {
      const shown = leaves(active.tree),
        unused = paneKeys.filter((p) => !shown.includes(p));
      if (!unused.length) {
        toast("모든 패널이 열려 있습니다.");
        return;
      }
      modal(
        "패널 추가",
        `<label>추가할 패널<select id="newPanel">${unused.map((p) => opt(p, names[p])).join("")}</select></label><label>기준 패널<select id="anchor">${shown.map((p) => opt(p, names[p])).join("")}</select></label><select id="dir">${opt("x", "오른쪽") + opt("y", "아래")}</select>`,
        () => {
          const anchor = value("anchor") as Panel;
          return commit(
            substitute(
              active.tree,
              anchor,
              split(
                anchor,
                value("newPanel") as Panel,
                value("dir") === "y" ? "y" : "x",
              ),
            )!,
          );
        },
        "추가",
      );
    });
  }

  const resize = new ResizeObserver(() => {
    if (e) {
      graph();
      render();
    }
  });
  function paint() {
    resize.disconnect();
    const root = node("#board");
    const pieces = leaves(active.tree);
    stash.append(...Object.values(panels));
    function build(t: Tree): HTMLElement {
      if (typeof t === "string") {
        const card = el("section", undefined, "ws-pane"),
          bar = el("div", undefined, "ws-handle");
        card.dataset.panel = t;
        bar.append(
          el("strong", "⠿　" + names[t]),
          el("span", undefined, "space"),
        );
        const zoom = el("button", expanded ? "복귀" : "⛶");
        zoom.onclick = () => {
          expanded = expanded ? null : t;
          paint();
        };
        bar.append(zoom);
        if (pieces.length > 1) {
          const close = el("button", "×");
          close.title = "패널 닫기";
          close.onclick = () => void commit(substitute(active.tree, t, null)!);
          bar.append(close);
        }
        bar.onpointerdown = (ev) => {
          if (expanded || ev.button || ev.target instanceof HTMLButtonElement)
            return;
          ev.preventDefault();
          bar.setPointerCapture(ev.pointerId);
          let over: HTMLElement | null = null,
            zone = "";
          bar.onpointermove = (v) => {
            over?.removeAttribute("data-drop");
            over =
              document
                .elementFromPoint(v.clientX, v.clientY)
                ?.closest<HTMLElement>(".ws-pane") ?? null;
            if (!over || over === card) return;
            const rect = over.getBoundingClientRect(),
              x = (v.clientX - rect.left) / rect.width,
              y = (v.clientY - rect.top) / rect.height,
              dist = [x, 1 - x, y, 1 - y, 0.26];
            zone = ["left", "right", "top", "bottom", "center"][
              dist.indexOf(Math.min(...dist))
            ];
            over.dataset.drop = zone;
          };
          bar.onpointerup = () => {
            const target = over?.dataset.panel as Panel;
            if (target && target !== t) void dock(t, target, zone);
          };
          bar.onlostpointercapture = () => {
            over?.removeAttribute("data-drop");
            bar.onpointermove = null;
            bar.onpointerup = null;
          };
        };
        card.append(bar, panels[t]);
        resize.observe(card);
        return card;
      }
      const group = el("div", undefined, "ws-split " + t.direction),
        a = build(t.first),
        grip = el("div", undefined, "ws-grip"),
        b = build(t.second);
      const set = (n: number) => {
        a.style.flex = String(n);
        b.style.flex = String(1 - n);
      };
      set(t.ratio);
      group.append(a, grip, b);
      grip.title = "끌어서 크기 조절";
      grip.onpointerdown = (ev) => {
        ev.preventDefault();
        grip.setPointerCapture(ev.pointerId);
        const box = group.getBoundingClientRect();
        let r = t.ratio;
        grip.onpointermove = (v) => {
          r = Math.min(
            0.9,
            Math.max(
              0.1,
              t.direction === "x"
                ? (v.clientX - box.left) / box.width
                : (v.clientY - box.top) / box.height,
            ),
          );
          set(r);
        };
        grip.onpointerup = () => {
          function resized(branch: Tree): Tree {
            if (typeof branch === "string") return branch;
            if (branch === t) return { ...branch, ratio: r };
            return {
              ...branch,
              first: resized(branch.first),
              second: resized(branch.second),
            };
          }
          if (r !== t.ratio) void commit(resized(active.tree));
        };
        grip.onlostpointercapture = () => {
          grip.onpointermove = null;
          grip.onpointerup = null;
        };
      };
      return group;
    }
    root.replaceChildren(build(expanded ?? active.tree));
    follow();
  }
  async function viewer() {
    const r = release;
    shell(
      r.title,
      `<div id="workspaceTools" class="ws-tools"></div><div id="board"><p>릴리스와 원본 대조 중…</p></div>`,
      tabs(false),
      true,
    );
    const stage = node(".ws-wide");
    stage.append($("error"), deck);
    deck.insertBefore(el("div"), $("scrub")).id = "noteTrack";

    const id = "ws:" + r.release + ":" + eid;
    const query = new URLSearchParams(location.hash.split("?")[1] || "");
    const previous = Number(
      query.get("row") ?? sessionStorage.getItem(pref() + ":row") ?? 0,
    );
    await choose(id, previous);
    if (!e || e.id !== id)
      throw Error($("error").textContent || "시연을 열 수 없습니다.");
    if (!e.workspace) throw Error("No pinned selection");
    info = { ...e.workspace, frames: e.t.length };
    if (
      query.has("row") &&
      (!Number.isInteger(previous) || previous < 0 || previous >= info.frames)
    )
      throw Error("행 범위를 확인하세요.");
    $("region").hidden = true;
    panels.image.append(caption);
    const defaults = defaultLayout();
    if (!Object.hasOwn(info.layouts, defaults.name))
      info.layouts[defaults.name] = [defaults];
    const versions = Object.values(info.layouts)
      .map((arr) => arr.at(-1)!)
      .sort((a, b) => b.created.localeCompare(a.created));
    const recent = index.recent[r.release];
    const requested = query.get("view");
    const label =
      requested ??
      (recent?.episode === eid ? (recent.name ?? defaults.name) : null);
    const picked = versions.find((v) => v.name === label);
    if (requested && !picked)
      throw Error("요청한 화면 구성을 찾을 수 없습니다.");
    const version = query.get("revision");
    if (version) {
      const entry =
        picked &&
        info.layouts[picked.name].find((v) => v.revision === Number(version));
      if (!requested || !entry) throw Error("요청한 화면 이력이 없습니다.");
      use(entry);
      toast("과거 구성입니다. 새 구성으로 저장할 수 있습니다.");
    }
    renderNotes();
    if (!version) use(picked ?? versions[0]);
    for (const id of ["camera", "channel", "dim"] as const)
      $(id).addEventListener("change", () => {
        const signal = $("channel").value;
        const original = Object.hasOwn(current().signals, signal)
          ? signal.replace(/^(capture_ts_ns\..*) Δs$/, "$1")
          : null;
        void commit(active.tree, active.name, {
          ...active,
          camera: $("camera").value || null,
          signal: original,
          axis: Number($("dim").value) || 0,
        });
      });
    document.addEventListener("workspace-row", follow);
    window.addEventListener("pagehide", () =>
      sessionStorage.setItem(pref() + ":row", String(i)),
    );
    new MutationObserver(follow).observe($("photos"), {
      attributes: true,
      attributeFilter: ["data-frame"],
    });
  }
  interface Machine {
    machine: string;
    host: string;
    enabled: boolean;
    connected: boolean;
  }
  interface Inventory {
    machine: string;
    owner: string;
    synced: string;
    metrics: {
      system: string;
      version: string;
      cpu_percent: number;
      cores: number;
      ram: { total: number; available: number };
      disk: { artifacts: { free: number }; state: { free: number } };
      gpu: {
        items: {
          name: string;
          used_mib: number;
          total_mib: number;
          percent: number | null;
        }[];
      };
    };
    project: { project: string; title: string }[];
    release: Dataset[];
    run: { project: string; run: string; experiment: string }[];
    artifact: Pick<
      Asset,
      "artifact" | "name" | "project" | "run" | "version" | "bytes" | "tags"
    >[];
  }
  function resources({ metrics: m }: Inventory) {
    const gpu = m.gpu.items
      .map(
        (g) =>
          `${html(g.name)} · ${g.percent ?? "—"}% · VRAM ${g.used_mib} / ${g.total_mib} MiB`,
      )
      .join("<br>");
    return `<div class="machine-stats"><div>CPU<b>${m.cpu_percent}% · ${m.cores} cores</b></div><div>RAM 여유<b>${bytes(m.ram.available)} / ${bytes(m.ram.total)}</b></div><div>아티팩트 공간 여유<b>${bytes(m.disk.artifacts.free)}</b></div><div>GPU<b>${gpu || "정보 없음"}</b></div></div>`;
  }
  async function machineJobs(machine: string, focus = "") {
    type Job = { id: string; status: string; title?: string };
    const read = () =>
      api<Job[]>("machine/jobs", { machine, request: { limit: 50 } });
    const jobs = await read();
    modal(
      machine + " · 작업 큐",
      `<div class="ws-row"><select id="remoteJob">${jobs.map((j) => opt(j.id, [j.status, j.title === j.id ? "" : j.title, j.id].filter(Boolean).join(" · "), j.id === focus)).join("") || opt("", "작업 없음")}</select>${btn("remoteSubmit", "＋ 작업 제출", "go")}</div><p id="jobState"></p><pre id="jobTail"></pre>`,
    );
    const select = node<HTMLSelectElement>("#remoteJob"),
      output = node("#jobTail"),
      state = node("#jobState");
    let rev = 0;
    async function refresh(seq: number) {
      if (seq !== rev || !dialog.open || !select.isConnected || !select.value)
        return;
      try {
        const log = await api<{ status: string; text: string }>(
          "machine/logs",
          { machine, request: { id: select.value, lines: 80 } },
        );
        if (seq !== rev) return;
        state.textContent = log.status + " · 최근 80줄";
        output.textContent = log.text;
        if (["queued", "running"].includes(log.status))
          window.setTimeout(() => void refresh(seq), 1800);
      } catch (e) {
        state.textContent = String(e);
      }
    }
    select.onchange = () => void refresh(++rev);
    void refresh(++rev);
    click("remoteSubmit", async () => {
      const items = await api<{ id: string; title: string }[]>(
        "machine/catalog",
        { machine },
      );
      if (!items.length) throw Error("해당 머신에 등록된 시연이 없습니다.");
      modal(
        machine + " · 원격 작업 제출",
        `<label>시연<select id="jobSource">${items.map((x) => opt(x.id, x.title + " / " + x.id)).join("")}</select></label><label>작업<select id="jobKind">${opt("audit", "데이터 검사")}${opt("flow", "광류 추론 · 프레임 0, 1")}</select></label><label>실행<select id="jobMode">${opt("queue", "큐에만 추가")}${opt("launch", "추가하고 즉시 실행 시도")}</select></label><p>${html(machine)}에 작업 한 건을 생성합니다. 연결을 닫아도 작업은 취소되지 않습니다.</p>`,
        async () => {
          const id = value("jobSource"),
            step =
              value("jobKind") === "audit"
                ? { task: "audit", ids: [id] }
                : { task: "infer", id, models: ["flow"], frames: [0, 1] };
          const result = await api<{ id: string; warning?: string }>(
            "machine/submit",
            {
              machine,
              spec: { steps: [step] },
              queue_only: value("jobMode") === "queue",
            },
          );
          dialog.close();
          toast(result.warning || "제출됨 · " + result.id);
          await machineJobs(machine, result.id);
        },
        "제출",
      );
    });
  }
  async function machines() {
    const [{ items: profiles }, { items: scopes }] = await Promise.all([
      api<{ items: Machine[] }>("machine/list"),
      api<{ items: Inventory[] }>("machine/inventory"),
    ]);
    const base = (name: string) =>
      name === "local"
        ? "/workspace"
        : "/workspace?machine=" + encodeURIComponent(name);
    const local = {
      machine: "local",
      host: "이 컴퓨터",
      enabled: true,
      connected: true,
    };
    const all = [local, ...profiles];
    shell(
      "Machines",
      `<div class="ws-row"><h1>머신</h1>${btn("machineAdd", "＋ SSH 머신 등록", "go")}</div>
    <div class="machine-grid">${all
      .map(({ machine: name, host, connected, enabled }, i) => {
        const d = scopes.find((s) => s.machine === name);
        return `<div class="ws-box"><div class="ws-row"><h2>${html(name)}</h2>${chip(!i ? "LOCAL" : connected ? "SSH 연결됨" : enabled ? "요청 시 연결" : "연결 해제")}</div>
      <small>${html(host)}${d ? "　·　" + html(d.metrics.system) + "　·　v" + html(d.metrics.version) : ""}</small>
      ${d ? resources(d) : "<p>연결하면 메타데이터를 가져옵니다.</p>"}
      <small>${d ? (i ? "캐시 · " : "조회 · ") + html(new Date(d.synced).toLocaleString()) : "동기화 전"}</small>
      <div class="ws-row">${enabled ? `<a href="${base(name)}">워크스페이스 열기 ↗</a>` : "<span></span>"}${i && enabled ? btn("jobs" + i, "작업 큐") + btn("off" + i, "연결 해제") : ""}${btn("sync" + i, enabled ? "새로 고침" : "연결", enabled ? "" : "go")}</div></div>`;
      })
      .join("")}</div>
    <div class="ws-row"><h2>통합 검색</h2><select id="machineFilter">${opt("", "모든 유형")}${["Project", "Release", "Run", "Artifact"].map((t) => opt(t, t)).join("")}</select><input type="search" id="machineSearch" placeholder="머신, ID, 이름, 태그" aria-label="통합 검색"></div>
    <p>원격 목록은 마지막 동기화 기준입니다. 원본 확인과 편집은 해당 머신에서 진행됩니다.</p><div id="machineRows"></div>`,
    );
    click("machineAdd", () =>
      modal(
        "SSH 머신 등록",
        input("machineName", "머신 ID") +
          input("machineHost", "기존 SSH 별칭") +
          `<p>신뢰할 수 있는 호스트 키와 비대화형 SSH 로그인이 필요합니다. 원격 PATH에 같은 버전의 robotctl을 설치하세요. 사용자 지정 경로는 Operations의 machine add에서 설정하세요.</p>`,
        async () => {
          await api("machine/add", {
            machine: value("machineName"),
            host: value("machineHost"),
          });
          location.reload();
        },
        "등록",
      ),
    );
    all.forEach(({ machine, enabled }, i) => {
      const act = async (action: string) => {
        if (i) {
          toast(machine + " · 요청 중…");
          await api("machine/" + action, { machine });
        }
        location.reload();
      };
      click("sync" + i, () => act(enabled ? "sync" : "connect"));
      if (i && enabled) {
        click("off" + i, () => act("disconnect"));
        click("jobs" + i, () => machineJobs(machine));
      }
    });
    function draw() {
      const rows: string[] = [],
        filter = value("machineFilter"),
        query = value("machineSearch").toLowerCase();
      for (const s of scopes) {
        const live = all.some((m) => m.machine === s.machine && m.enabled);
        const add = (
          kind: string,
          title: string,
          desc: string,
          path: string,
        ) => {
          if (
            (filter && filter !== kind) ||
            ![s.machine, title, desc].join(" ").toLowerCase().includes(query)
          )
            return;
          const body = `${chip(s.machine)}<div><b>${html(title)}</b><small>${kind}　·　${html(desc)}</small></div>`;
          rows.push(
            live
              ? `<a class="ws-item" href="${html(base(s.machine) + "#" + path)}">${body}<span>열기　›</span></a>`
              : `<div class="ws-box ws-item">${body}<span>캐시</span></div>`,
          );
        };
        s.project.forEach((p) =>
          add("Project", p.title, p.project, "project/" + p.project),
        );
        s.release.forEach((r) =>
          add("Release", r.title, r.release, "data/" + r.release),
        );
        s.run.forEach((r) =>
          add(
            "Run",
            r.run,
            r.project + " / " + r.experiment,
            "project/" + r.project + "/runs",
          ),
        );
        s.artifact.forEach((a) =>
          add(
            "Artifact",
            a.name + " · v" + a.version,
            [a.project, a.run, bytes(a.bytes), a.artifact, ...a.tags]
              .filter(Boolean)
              .join(" / "),
            "project/" + a.project + "/artifacts/" + a.artifact,
          ),
        );
      }
      node("#machineRows").innerHTML =
        rows.join("") || "<p>표시할 항목이 없습니다.</p>";
    }
    node("#machineSearch").oninput = draw;
    node("#machineFilter").onchange = draw;
    draw();
  }

  async function start() {
    const home = node(".frame");
    document.title = "RobotOps Workspace";
    stash.hidden = true;
    home.hidden = true;
    home.style.display = "none";
    node("header").style.display = "none";
    document.body.append(app, stash, dialog, notice);
    stash.append(...Object.values(panels));
    const [route, id, ep] = location.hash.slice(1).split("?")[0].split("/");
    if (route === "machines" && remoteMachine) {
      location.replace("/workspace#machines");
      return;
    }
    index = await api<Index>("list");
    if (route === "machines") return machines();
    if (route === "settings") {
      const paths = await api<Record<string, string>>("settings");
      shell(
        "Settings",
        `<h1>${remoteMachine ? html(remoteMachine) : "로컬"} 작업 공간</h1><div class="ws-box"><h2>저장 위치</h2>${pre(paths)}<p>원본은 외부 경로에서 읽습니다. 프로젝트, 릴리스, 초안과 화면 구성은 해당 머신의 SQLite에 저장합니다.</p></div>
        <div class="ws-box"><h2>CLI 및 AI 연결</h2><p>동일한 ROBOTOPS_HOME을 사용하세요. 경로를 바꾸려면 실행 환경을 설정한 뒤 다시 시작하세요.</p><pre>robotctl workspace settings
robotctl workspace schema
robotctl mcp --probe</pre><a href="/">Episode Inspector 열기 ↗</a></div>`,
      );
      return;
    }
    if (route === "artifacts") return globalResults();
    if (route === "artifact") return detail(id, ep);
    if (route === "projects" || route === "project")
      return projectPage(id, ep, location.hash.split("/")[3]);
    if (route !== "data" && route !== "lineage") return datasets();
    release = rel(id);
    eid = ep || index.recent[id]?.episode || Object.keys(release.episodes)[0];
    if (!Object.hasOwn(release.episodes, eid)) throw Error("잘못된 에피소드");
    if (route === "lineage") return lineage();
    try {
      await viewer();
    } catch (error) {
      shell(
        release.title,
        `<div class="ws-box"><h2>시연을 열 수 없습니다.</h2><p>${html(error)}</p>${link("lineage/" + id + "/" + eid, "리니지에서 원본 확인")}</div>`,
        tabs(false),
      );
    }
  }
  window.addEventListener("hashchange", () => location.reload());
  start().catch((err) => {
    app.innerHTML = `<div class="ws-content"><a href="/workspace#machines">← Machines</a>　${link("datasets", "Datasets")}<p>${html(err)}</p></div>`;
  });
}
