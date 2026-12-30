// The shared viewer owns decoding, clock alignment and rendering.
// Reparent its actual panels so one row drives every workspace surface.
namespace Workspace {
  type Panel = Dock.Panel;
  type Tree = Dock.Tree;

  interface Layout {
    name: string;
    tree: Tree;
    revision: number;
    camera?: string | null;
    signal?: string | null;
    charts?: Signals.Settings;
    stream?: string | null;
    reference?: number;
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
  interface Viewport {
    release: string;
    episode: string;
    digest: string;
    row: number;
    yaw: number;
    pitch: number;
    zoom: number;
    space: string;
    mode: string;
    depth: number;
    overlay: boolean;
    skeleton: boolean;
    trail: string;
    loop: boolean;
    speed: string;
    notes: string;
    ranges: Signals.Ranges;
  }
  interface Resume {
    last: "project" | "viewer" | null;
    project: string | null;
    viewer: Viewport | null;
  }
  export interface Info {
    viewport?: Viewport;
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
      registered: string;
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
  const tr = (en: string, ko: string) => (isKorean ? ko : en);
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
  const { panels, stash, deck, board, tools: toolbar } = Dock.surface(),
    caption = el("div", undefined, "ws-caption");
  let timeout = 0;
  let routeController = new AbortController();
  let mounted = false,
    navigateAfterSave = false;
  const scrollPositions = new Map<string, number>();
  let routeKey = "";
  const cancelled = (err: unknown) =>
    err instanceof DOMException && err.name === "AbortError";
  async function optional<T>(result: Promise<T>) {
    try {
      return await result;
    } catch (err) {
      if (cancelled(err)) throw err;
      return null;
    }
  }
  function toast(s: string) {
    clearTimeout(timeout);
    notice.textContent = s;
    timeout = window.setTimeout(() => (notice.textContent = ""), 5000);
  }
  function fail(reason: unknown) {
    if (cancelled(reason)) return;
    const msg = reason instanceof Error ? reason.message : String(reason);
    if (dialog.open) node(".ws-problem").textContent = msg;
    else toast(msg);
  }
  async function api<T>(action: string, body: unknown = {}): Promise<T> {
    const { signal } = routeController;
    const monitored = [
      "register",
      "refresh",
      "derive",
      "materialize",
      "recreate",
      "export-copy",
      "verify",
    ].includes(action);
    const initial = dialog.open ? dialog.firstElementChild : null;
    const background = monitored
      ? window.setTimeout(() => {
          if (signal.aborted) return;
          if (initial && dialog.firstElementChild === initial) dialog.close();
          toast(
            isKorean
              ? "작업에서 진행 상황을 확인하세요."
              : "Follow progress in Tasks.",
          );
          WorkspaceTasks.refresh();
        }, 450)
      : 0;
    try {
      const r = await fetch("workspace/" + action, {
        signal: [
          "list",
          "manifest",
          "lineage",
          "inspect",
          "tasks",
          "usage-summary",
          "usage-history",
          "primitive",
          "notifications",
          "release-list",
          "cleanup",
          "machine/list",
          "machine/browse",
          "machine/inventory",
          "artifact/search",
          "artifact/preview",
        ].includes(action)
          ? signal
          : undefined,
        keepalive: action === "remember-view",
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
      signal.throwIfAborted();
      if (!r.ok) throw Error(data.error || "Workspace request failed");
      // A user can open another dialog while the first operation runs.
      if (
        monitored &&
        initial &&
        dialog.open &&
        dialog.firstElementChild !== initial
      )
        throw new DOMException("Dialog replaced", "AbortError");
      if (
        [
          "derive",
          "register",
          "refresh",
          "recreate",
          "delete-release",
          "run",
          "project",
        ].includes(action)
      )
        Directory.changed();
      return data;
    } finally {
      if (monitored) {
        clearTimeout(background);
        WorkspaceTasks.refresh();
      }
    }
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
    action = ui("Save"),
  ) {
    stop();
    dialog.innerHTML = `<div class="ws-row"><h2>${html(title)}</h2>${btn("dismiss", ui("Close"))}</div>${body}<div class="ws-problem" role="alert"></div>${submit ? btn("confirm", action, "go") : ""}`;
    click("dismiss", () => dialog.close());
    if (submit) click("confirm", submit);
    if (!dialog.open) dialog.showModal();
  }
  function go(path: string) {
    if (location.hash === "#" + path) void navigate();
    else location.hash = path;
  }
  type Crumb = [label: string, route: string];
  const projectRoot: Crumb = [ui("Projects"), "projects"];
  const datasetRoot: Crumb = [tr("Datasets", "데이터셋"), "datasets"];
  function trail(title: string, parents: Crumb[]) {
    const links = parents.map(
      ([label, path]) =>
        `<a href="#${html(path)}" title="${html(label)}">${html(label)}</a>`,
    );
    links.push(
      `<strong aria-current="page" title="${html(title)}">${html(title)}</strong>`,
    );
    return links.join('<span aria-hidden="true">›</span>');
  }
  function shell(
    title: string,
    content: string,
    tabs = "",
    wide = false,
    parents: Crumb[] = [],
  ) {
    app.inert = false;
    const route = location.hash.slice(1).split(/[/?]/)[0];
    const settings = [
      "settings",
      "appearance",
      "models",
      "docs",
      "machines",
      "storage",
      "usage",
    ].includes(route);
    if (settings) {
      if (route === "settings") title = ui("Settings");
      else {
        parents = [[ui("Settings"), "settings"]];
        if (route === "appearance") title = tr("Appearance", "화면 설정");
        if (route === "storage") title = ui("Storage");
        if (route === "machines") title = ui("Machines");
      }
      const activeTab = route === "settings" ? "appearance" : route;
      const tab = (key: string, t: string) =>
        link(key, t, key === activeTab ? "selected" : "");
      tabs =
        tab("appearance", tr("Appearance", "화면 설정")) +
        tab("models", LocalSettings.modelTitle) +
        `<a href="workspace#machines" class="${route === "machines" ? "selected" : ""}">${ui("Machines")}</a>` +
        tab("storage", ui("Storage")) +
        tab("usage", AIUsage.title) +
        tab("docs", LocalSettings.docsTitle);
    }
    const recording = route === "data" || route === "lineage";
    if (recording) {
      parents = [datasetRoot];
      if (route === "lineage") {
        parents.push([title, "data/" + release.release + "/" + eid]);
        title = ui("Lineage");
      }
    }
    if (route === "artifacts") parents = [projectRoot];
    if (route === "sources") {
      parents = [datasetRoot];
      title = tr("Sources", "원본");
    }
    const context = recording
      ? `<span class="ws-chip" title="${html(release.release)}">${html(release.release)}</span>`
      : "";
    const section = settings
      ? "settings"
      : route === "tasks"
        ? route
        : ["project", "projects", "artifact", "artifacts"].includes(route)
          ? "projects"
          : "datasets";
    const selected = (name: string) => (section === name ? "chosen" : "");
    app.innerHTML = `<nav class="ws-side"><div class="ws-brand">${node("header .logo").outerHTML}</div>
    <small>${remoteMachine ? "REMOTE · " + html(remoteMachine) : "WORKSPACE"}</small>
    ${link("projects", "▤　" + ui("Projects"), selected("projects"))}
    ${link("datasets", "▱　" + tr("Datasets", "데이터셋"), selected("datasets"))}
    <div class="ws-foot">${remoteMachine ? '<a href="workspace">←　Local workspace</a>' : ""}${link("settings", "⚙　" + ui("Settings"), selected("settings"))}
    <small id="machineStatus">${remoteMachine ? html(remoteMachine) : ui("Local")}</small></div></nav>
    <div class="ws-body"><div class="ws-top">
    ${remoteMachine ? chip("SSH · " + remoteMachine) : ""}
    <nav class="ws-path" aria-label="${tr("Breadcrumb", "현재 경로")}">${trail(title, parents)}</nav>
    ${tabs ? `<div class="ws-tabs${recording ? " inline" : ""}">${context}${tabs}</div>` : ""}<a id="taskLink" hidden href="#tasks">${WorkspaceTasks.title}</a>${btn("lifeAlerts", tr("Alerts", "알림"))}${Assistant.button}${wide ? Preferences.button : ""}</div><div class="${wide ? "ws-wide" : "ws-content"}">${content}</div></div>`;
    if (!node("#directory") && route !== "machines") void connectionStatus();
    Lineage.attach(app, api);
    Releases.attach();
    WorkspaceTasks.attach(routeController.signal, api, bytes, fail);
  }
  async function connectionStatus() {
    const target = node("#machineStatus");
    if (!target?.isConnected || document.hidden) return;
    try {
      const profiles = await api<{ items: Machine[] }>("machine/list");
      if (target.isConnected) Directory.status(profiles.items);
    } catch {
      if (target.isConnected)
        target.textContent = tr("Status unavailable", "상태 확인 불가");
    }
  }
  window.setInterval(connectionStatus, 30000);
  function datasetRow(r: Release) {
    return `<a class="ws-item" href="#data/${r.release}"><div><b>${html(r.title)}</b><small>${html([...new Set(Object.values(r.episodes).map((v) => v.family))].join(" · "))}　${ui("·　Recordings")} ${Object.keys(r.episodes).length}${isKorean ? "개" : ""}</small></div>${chip(r.release)}<span>${ui("Open viewer　›")}</span></a>`;
  }
  function rel(ref: string) {
    const r = index.release.find((x) => x.release === ref);
    if (!r) throw Error(ui("Release not found."));
    return r;
  }
  async function datasets() {
    const directory = await Directory.open(
      "dataset",
      api,
      routeController.signal,
      fail,
    );
    shell(
      ui("Datasets"),
      `<div class="ws-row directory-actions" id="ownerActions">${btn("viewLibrary", Views.label + directory.suffix)}${btn("catalogAdd", ui("Register from catalog") + directory.suffix)}${btn("compose", ui("＋ Create release") + directory.suffix, "go")}</div>
      ${Releases.controls(true)}<section id="directory"></section>`,
    );
    click("viewLibrary", async () => {
      index = await api<Index>("list");
      await Views.library();
    });
    directory.mount(
      node("#directory"),
      `<div class="ws-box"><h2>${ui("Register your first dataset")}</h2><p>${tr("Choose recordings from the catalog. Originals stay unchanged.", "목록에서 녹화를 선택하세요. 원본은 변경되지 않습니다.")}</p></div>`,
      node("#ownerActions"),
    );
    click("catalogAdd", async () => {
      const { episodes } = await get<{ episodes: EpisodeInfo[] }>(
        ownerPath("catalog?details=1"),
        routeController.signal,
      );
      if (!episodes.length) {
        modal(
          ui("No recordings available"),
          `<p>${tr("Register recordings on this machine before publishing a release.", "릴리스를 발행하려면 이 머신에 먼저 녹화를 등록하세요.")}</p>`,
        );
        return;
      }
      modal(
        ui("Publish first release from catalog"),
        input("ds", ui("Dataset ID (letters, numbers, _ or -)")) +
          input("name", ui("Name")) +
          `<label>${ui("Select one or more recordings")}<select multiple id="sources">${episodes.map((d) => opt(d.id, d.title + " / " + d.id)).join("")}</select></label><p>${ui("Calculates full hashes for the selection and calibration files. Register new files with add on their host.")}</p>`,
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
        ui("Register and publish"),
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
  const reviewTime = new Intl.DateTimeFormat(isKorean ? "ko-KR" : "en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
  });
  function timestamp(value: string) {
    const date = new Date(value);
    return html(
      Number.isFinite(date.getTime()) ? reviewTime.format(date) : value,
    );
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
    const items = await assets();
    const filter = (id: string, label: string, values: string[]) =>
      `<select id="${id}" aria-label="${label}">${opt("", label)}${[
        ...new Set(values),
      ]
        .sort()
        .map((x) => opt(x, x))
        .join("")}</select>`;
    shell(
      ui("Artifacts"),
      `<h1>${ui("All artifacts")}</h1>
    <div class="ws-tools asset-filters"><input id="artifactQuery" placeholder="${ui("Search names, runs, tags and metadata")}">${filter(
      "assetProject",
      ui("All projects"),
      items.flatMap((a) => a.projects),
    )}${filter(
      "assetKind",
      ui("All types"),
      items.map((a) => a.type),
    )}${filter(
      "assetRepo",
      ui("All repositories"),
      items.flatMap((a) => Object.keys(a.repositories)),
    )}</div>
    <p id="assetCount"></p><div id="results"></div>`,
    );
    for (const select of app.querySelectorAll<HTMLSelectElement>(
      ".asset-filters select",
    ))
      select.hidden = select.options.length <= 2;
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
      node("#assetCount").textContent =
        ui("Results · ") + selected.length + (isKorean ? "개" : "");
      node("#results").innerHTML =
        assetRows(selected, project) ||
        `<p>${tr("No matching artifacts.", "일치하는 아티팩트가 없습니다.")}</p>`;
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
      box.textContent = ui("No points available.");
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
    const dots = new THREE.Points(g, new THREE.PointsMaterial());
    cloud.add(dots);
    const canvas = renderer.domElement;
    camera.position.z = 2.8;
    box.replaceChildren(canvas);
    function draw() {
      dots.material.color.set(appearance.cloud);
      dots.material.size = (0.014 * appearance.size) / 3;
      renderer.render(cloud, camera);
    }
    const obs = new ResizeObserver(() => {
      if (!canvas.isConnected) {
        document.removeEventListener("cloud-style", draw);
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
    routeController.signal.addEventListener(
      "abort",
      () => {
        obs.disconnect();
        g.dispose();
        dots.material.dispose();
        renderer.dispose();
      },
      { once: true },
    );
    document.addEventListener("cloud-style", draw, {
      signal: routeController.signal,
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
  const sections = new Map([
    ["home", ui("Overview")],
    ["runs", ui("Experiments & runs")],
    ["artifacts", tr("Artifacts", "아티팩트")],
    ["reports", tr("Reports", "보고서")],
    ["inputs", ui("Releases")],
  ]);
  function projectTabs(project: string, tab: string) {
    return Array.from(sections, ([k, s]) =>
      link("project/" + project + "/" + k, s, tab === k ? "selected" : ""),
    ).join("");
  }
  function projectPath(
    project: string,
    tab: string,
    focus?: string,
  ): [string, Crumb[]] {
    const parents: Crumb[] = [projectRoot];
    const title =
      index.project.find((p) => p.project === project)?.title || project;
    const base = "project/" + project + "/";
    const section = sections.get(tab);
    if (!section || (tab === "home" && !focus)) return [title, parents];
    parents.push([title, base + "home"]);
    if (!focus) return [section, parents];
    if (tab !== "home") parents.push([section, base + tab]);
    return [focus, parents];
  }
  async function detail(id: string, context?: string) {
    const [a, trace, all] = await Promise.all([
      assetApi<FileSet>("inspect", { artifact: id }),
      assetApi<Trace>("lineage", { artifact: id }),
      assets(),
    ]);
    const project =
      index.project.find((p) => p.project === context)?.project || a.project;
    const files = Object.entries(a.manifest);
    const [title, parents] = projectPath(
      project,
      "artifacts",
      a.name + " · v" + a.version,
    );
    shell(
      title,
      `<div class="ws-row"><h1>${html(a.name)} ${chip("v" + a.version)}</h1>${btn("artifactViewer", ui("Viewer"), "go")}</div>
    <p>${html(a.type)}　·　${bytes(a.bytes)}　·　${html(a.retention)}　·　${timestamp(a.created)}　<span id="assetStatus"></span></p>
    <div class="ws-box"><div class="ws-row"><h2>${ui("Files")} ${a.files}${isKorean ? "개" : ""}</h2>${files.length === 1 ? html(files[0][0]) : ""}<select id="filePick" ${files.length === 1 ? "hidden" : ""}>${files.map(([name, info]) => opt(name, name + " · " + bytes(info.size))).join("")}</select></div><div id="assetPreview"></div></div>
    <div class="ws-box">${Lineage.slot("artifact", a.artifact)}
    <p>${ui("Origin")}　${link("project/" + a.project + "/artifacts", a.project)}　${html(trace.producer?.summary || "")}</p>
    ${trace.shared.length ? `<p>${ui("Shared with")}　${trace.shared.map((p) => link("project/" + p + "/artifacts", p)).join(" · ")}</p>` : ""}</div>
    <details class="ws-box"><summary>${ui("Metadata · Code · SHA-256")}</summary>${btn("checkAsset", ui("Verify integrity"))}<code id="fileSha"></code>${pre({ id, digest: a.digest, tags: a.tags, metadata: a.metadata, repositories: a.repositories, inputs: a.inputs, datasets: a.datasets })}</details>
    ${a.versions.length > 1 ? `<div class="ws-box"><h2>${ui("Version history")}</h2>${badgeList(a.versions, all, project)}</div>` : ""}`,
      projectTabs(project, "artifacts"),
      false,
      parents,
    );
    click("checkAsset", async () => {
      const v = await assetApi<{ status: string; failed: string[] }>("verify", {
        artifact: id,
      });
      node("#assetStatus").textContent =
        v.status === "match"
          ? ui("✓ All files match")
          : ui("Mismatch · ") + v.failed.join(", ");
    });
    const select = node<HTMLSelectElement>("#filePick"),
      box = node("#assetPreview");
    async function preview() {
      const file = select.value;
      node("#artifactViewer").hidden = !Views.supported(
        file,
        a.manifest[file].size,
      );
      node("#fileSha").textContent = "SHA-256  " + a.manifest[file].sha256;
      box.textContent = ui("Checking…");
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
          box.replaceChildren(Views.textPreview(file, v.text, v.truncated));
        else box.textContent = v.message || ui("No preview");
      } catch (err) {
        if (select.value === file) box.textContent = String(err);
      }
    }
    click("artifactViewer", () => Views.artifact(id, select.value));
    select.onchange = () => void preview();
    await preview();
  }

  async function projects() {
    const directory = await Directory.open(
      "project",
      api,
      routeController.signal,
      fail,
    );
    shell(
      ui("Projects"),
      `<div class="ws-row directory-actions" id="ownerActions"><span>${link("artifacts", tr("All artifacts", "전체 아티팩트") + directory.suffix)}</span>${btn("viewLibrary", Views.label + directory.suffix)}${btn("create", ui("＋ Project") + directory.suffix, "go")}</div><section id="directory"></section>`,
    );
    click("viewLibrary", async () => {
      index = await api<Index>("list");
      await Views.library();
    });
    directory.mount(
      node("#directory"),
      `<p>${ui("Start with a name and a research goal.")}</p>`,
      node("#ownerActions"),
    );
    click("create", () =>
      modal(
        ui("Create project"),
        input("pid", "ID") +
          input("name", ui("Name")) +
          input("goal", ui("Research goal")) +
          input("repos", ui("Repository paths or URLs (comma-separated)")),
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
  }
  async function projectPage(id: string, tab = "home", focus?: string) {
    const p = index.project.find((x) => x.project === id);
    if (!p)
      throw Error(
        tr(
          "Project unavailable on this machine. Refresh the project list.",
          "이 머신에서 프로젝트를 찾을 수 없습니다. 목록을 동기화하세요.",
        ),
      );
    if (tab === "artifacts" && focus) return detail(focus, p.project);
    if (canRemember)
      void api("remember-view", { project: p.project }).catch(saveError);
    const project = p.project,
      links = index.link.filter((x) => x.project === project),
      reports = index.report.filter((x) => x.project === project).reverse(),
      runs = index.run.filter((x) => x.project === project).reverse();
    const results =
      tab === "reports" || tab === "inputs" ? [] : await assets(project);
    const counts = new Map<string, number>();
    const reportCounts = new Map<string, number>();
    for (const report of reports)
      for (const run of report.runs)
        reportCounts.set(run, (reportCounts.get(run) ?? 0) + 1);
    for (const a of results)
      if (a.project === project && a.run)
        counts.set(a.run, 1 + (counts.get(a.run) ?? 0));
    const repos = index.repo_links
      .filter((r) => r.project === project)
      .map((r) => r.repository);
    const snapshots = index.snapshots.filter((s) =>
      repos.includes(s.repository),
    );
    const tabs = projectTabs(project, tab);
    const home = tab === "home";
    const rows = home ? runs.slice(0, 3) : runs;
    const base = "project/" + project + "/";
    const section = (title: string, body: string, action = "") =>
      `<div class="ws-row result-heading"><h2>${html(title)}</h2>${action}</div>${body}`;
    const reportCard = (x: Index["report"][number]) =>
      `<a class="ws-item report-card" href="#${base}reports/${x.report}"><div><small>${home ? tr("Latest report", "최근 보고서") : tr("Report", "보고서")} · ${html(x.registered.slice(0, 10))}</small><b>${html(x.title)}</b><small>${html(x.method)}</small></div><span>${tr("Open report", "보고서 열기")}　›</span></a>`;
    const report = tab === "reports" && reports.find((x) => x.report === focus);
    const inputLink = (ref: string, evidence = false) =>
      index.release.some((r) => r.release === ref)
        ? evidence
          ? `<span>${link("lineage/" + ref, ref)} · <span data-evidence="${html(ref)}">${ui("Unverified")}</span></span>`
          : link("data/" + ref, ref + " · " + ui("Open viewer　›"))
        : `<span>${html(ref)} · ${tr("Deleted", "삭제됨")}</span>`;
    const runCard = (x: Index["run"][number]) => {
      const outputs = counts.get(x.run) ?? 0;
      return `<details class="ws-box run-evidence" id="run-${x.run}" data-run="${x.run}" ${x.run === focus ? "open" : ""}><summary>${html(x.experiment)} ${chip(x.run)} <span class="run-count">${html(x.registered.slice(0, 10))} · ${tr("Artifacts", "아티팩트")} ${outputs} · ${tr("Reports", "보고서")} ${reportCounts.get(x.run) ?? 0}</span><span class="run-summary">${html(x.summary)}</span></summary>
      ${Lineage.slot("run", x.run, project)}
      <div class="run-viewers">${x.inputs.map((ref) => inputLink(ref)).join("")}</div>
      <details><summary>${ui("Code and settings")}</summary><p>${ui("Verified at registration ·")} ${timestamp(x.registered)}</p>${x.job ? btn("receipt-" + x.run, ui("Verify job history · ") + x.job) : ""}${pre({ code: x.code, revisions: x.revisions, settings: x.settings, job: x.job, manifests: x.manifests, artifacts: x.artifact_pins })}</details></details>`;
    };
    let content = "";
    if (home && reports.length) content += reportCard(reports[0]);
    if (tab === "reports") {
      if (report) {
        const refs = new Set(
          runs
            .filter((r) => report.runs.includes(r.run))
            .flatMap((r) => r.inputs),
        );
        content = `<div class="ws-row"><h1>${html(report.title)}</h1>${btn("showLineage", ui("Lineage") + " ↓")}</div>
        <div class="ws-box report-view"><iframe sandbox="allow-scripts" title="Report" src="${html(ownerPath("workspace-report?project=" + project + "&report=" + report.report))}"></iframe>
        <p>${html(report.method)} · ${timestamp(report.registered)}</p>
        ${Lineage.slot("report", report.report, project)}
        <div class="run-viewers">${[...refs].map((ref) => inputLink(ref, true)).join("")}</div>
        <details><summary>SHA-256</summary><code>${html(report.digest)}</code></details></div>`;
      } else
        content =
          reports.map(reportCard).join("") ||
          `<p>${tr("No reports yet.", "아직 보고서가 없습니다.")}</p>`;
    }
    if ((home && runs.length) || tab === "runs") {
      content += section(
        home ? tr("Recent runs", "최근 실험") : ui("Experiments & runs"),
        rows.map(runCard).join(""),
        home ? "" : btn("addRun", ui("Register existing run")),
      );
      if (!rows.length)
        content += `<p>${ui("Connect an external run to input releases.")}</p>`;
    }
    if (tab === "artifacts" || (home && results.length))
      content += section(
        home ? ui("Recent artifacts") : ui("Project artifacts"),
        assetRows(home ? results.slice(0, 3) : results, project) ||
          `<p>${tr("No outputs yet.", "아직 결과물이 없습니다.")}</p>`,
      );
    if ((home && links.length) || tab === "inputs") {
      const inputs = links.map((x) => datasetRow(rel(x.release))).join("");
      content += section(
        tr("Default input releases", "기본 입력 릴리스"),
        inputs,
        home
          ? ""
          : index.release.length
            ? btn("link", ui("Manage links"))
            : `<p>${tr("No input releases available.", "사용할 입력 릴리스가 없습니다.")}</p>`,
      );
    }
    if (home && (p.goal || repos.length || p.repositories?.length))
      content += `<details class="ws-box"><summary>${tr("Project details", "프로젝트 정보")}</summary><p>${html(p.goal)}</p>${repos.map(chip).join("")}${p.repositories?.map((r) => `<code>${html(r)}</code>`).join(" ") || ""}</details>`;
    if (
      home &&
      !reports.length &&
      !runs.length &&
      !results.length &&
      !links.length
    )
      content += `<p>${tr("Results will appear here when a run is recorded.", "실험이 기록되면 여기에 결과가 표시됩니다.")}</p>`;
    const [title, parents] = projectPath(
      project,
      tab,
      report
        ? report.title
        : home || tab === "runs"
          ? rows.find((row) => row.run === focus)?.run
          : undefined,
    );
    shell(title, content, tabs, false, parents);
    if (report)
      click("showLineage", () =>
        node(".report-view .flow").scrollIntoView({ block: "center" }),
      );
    for (const item of app.querySelectorAll<HTMLDetailsElement>(
      ".run-evidence",
    )) {
      item.addEventListener("toggle", () => {
        if (!item.isConnected) return;
        const dest = "#" + base + tab + "/" + item.dataset.run;
        if (
          (item.open && location.hash !== dest) ||
          (!item.open && location.hash === dest)
        ) {
          history.replaceState(null, "", item.open ? dest : "#" + base + tab);
          routeKey = location.hash;
          node(".ws-path").innerHTML = trail(
            ...projectPath(
              project,
              tab,
              item.open ? item.dataset.run : undefined,
            ),
          );
        }
      });
    }
    if (tab === "home" || tab === "runs")
      for (const run of rows) {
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
            ui("Job history · ") + run.job,
            `<p>${pin?.pinned ? ui("Matches the registration receipt") : ui("Current job verified · No original receipt")} · ${proof.files}${ui(" files ·")} ${bytes(proof.bytes)}</p>${pre(proof)}`,
          );
        });
      }
    for (const item of app.querySelectorAll<HTMLElement>("[data-evidence]")) {
      const ref = item.dataset.evidence!;
      void (async () => {
        item.textContent = ui("Checking sources…");
        try {
          const v = await api<CheckResult>("verify", { release: ref });
          item.textContent =
            v.status === "match"
              ? ui("✓ Sources match")
              : ui("⚠ Historical record · ") + v.status;
        } catch {
          item.textContent = ui("⚠ Unverified sources");
        }
      })();
    }
    if (tab === "inputs" && index.release.length)
      click("link", () =>
        modal(
          ui("Link input releases"),
          `<select id="pick">${index.release.map((x) => opt(x.release, x.title + " · " + x.release)).join("")}</select><p>${ui("This updates the default link for the dataset. Existing run inputs stay unchanged.")}</p>`,
          async () => {
            const r = rel(value("pick"));
            await api("link", {
              project,
              release: r.release,
              previous: links.find((x) => x.dataset === r.dataset)?.release,
            });
            void navigate();
          },
          ui("Confirm links"),
        ),
      );
    if (tab === "runs")
      click("addRun", () =>
        modal(
          ui("Register run"),
          input("study", ui("Experiment")) +
            input("run", ui("Run ID")) +
            input("runJob", ui("Related job ID (optional)")) +
            input("code", ui("Code version")) +
            input("summary", ui("Result summary")) +
            input("params", ui("Configuration JSON"), "{}") +
            `<label>${ui("Input artifacts")}<select multiple id="runAssets">${assetOptions(results)}</select></label><label>${ui("Repository state")}<select multiple id="runSnapshots">${snapshots.map((s) => opt(s.snapshot, s.repository + " · " + s.commit.slice(0, 9) + (s.dirty ? " · dirty" : ""))).join("")}</select></label><label>${ui("Inputs used")}<select multiple id="inputs">${links.map((l) => opt(l.release, l.release, true)).join("")}</select></label><p>${ui("Registration checks sources without starting a new experiment.")}</p>`,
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
            void navigate();
          },
        ),
      );
  }
  const selection = () => ({ release: release.release, episode: eid });
  const tabs = (l: boolean) =>
    link(
      "data/" + release.release + "/" + eid,
      ui("Viewer"),
      l ? "" : "selected",
    ) +
    link(
      "lineage/" + release.release + "/" + eid,
      ui("Lineage"),
      l ? "selected" : "",
    ) +
    (Object.keys(release.parents).length
      ? btn("manageRelease", tr("Manage release", "릴리스 관리"))
      : "");
  async function lineage() {
    const r = release,
      ref = r.release;
    shell(r.title, `<p>${ui("Checking file hashes…")}</p>`, tabs(true));
    const m = await api<Manifest>("manifest", { release: ref });
    const linked = index.link.filter((x) => x.release === ref);
    const siblings = index.release.filter((x) => x.dataset === r.dataset);
    const refs = (rows: Release[]) =>
      rows
        .map((x) => link("lineage/" + x.release, x.release, "ws-chip"))
        .join(" ") || "—";
    shell(
      r.title,
      `<div class="ws-row"><h1>${ref}</h1>${btn("compose", ui("＋ Combine or annotate"), "go")}${m.spec ? btn("refresh", ui("Publish new source version")) : ""}</div>
 <div class="ws-box">${Lineage.slot("release", ref)}
 ${linked.length ? `<p>${tr("Default input releases", "기본 입력 릴리스")}　${linked.map((l) => link("project/" + l.project + "/inputs", l.project)).join(" · ")}</p>` : ""}
 ${siblings.length > 1 ? `<p>${ui("All versions")}　${refs(siblings)}</p>` : ""}</div>
 <div class="ws-box"><h2 id="sourceCheck" role="status">${ui("Checking file hashes…")}</h2><div id="sourceDiff"></div>
 <details><summary>${ui("Metadata · Code · SHA-256")}</summary><p>${html(m.spec?.path || m.spec?.catalog_ids.join(", ") || ui("Derived release"))}</p><code>SHA-256　${r.digest}</code>
 ${m.total ? `<details><summary>${ui("SHA-256 by path ·")} ${m.total}${isKorean ? "개" : ""}</summary><div id="hashes">${pre(m.files)}</div>${m.total > 100 ? btn("more", ui("Next 100")) : ""}</details>` : ""}</details></div>
 <h2>${ui("Episode")}</h2>${Object.entries(r.episodes)
   .map(([id, d]) =>
     link(
       "data/" + ref + "/" + id,
       d.title +
         ui("　·　Annotations ") +
         d.annotations +
         (isKorean ? "개" : ""),
       "ws-item",
     ),
   )
   .join("")}`,
      tabs(true),
    );
    const status = node("#sourceCheck"),
      diff = node("#sourceDiff");
    void api<CheckResult>("verify", { release: ref })
      .then((v) => {
        status.textContent =
          v.status === "match"
            ? ui("✓ Sources match")
            : ui("Check sources · ") + v.status;
        if (v.status !== "match") diff.innerHTML = pre(v);
      })
      .catch(() => {
        status.textContent = ui("⚠ Unverified sources");
      });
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
          ui("Recheck all sources"),
          `<p>${ui("Publish a new version. Project links stay unchanged.")}</p>`,
          async () => {
            const next = await api<Release>("refresh", {
              dataset: r.dataset,
              previous: Math.max(...siblings.map((x) => x.version)),
            });
            go("lineage/" + next.release);
          },
          ui("Publish"),
        ),
      );
    click("compose", () => compose(r));
  }

  async function compose(from?: Release) {
    const fresh = await api<Index>("list");
    const available = await assets();
    const derived = from && Object.keys(from.parents).length > 0;
    modal(
      ui("Create release"),
      input("ds", ui("Target dataset ID"), derived ? from.dataset : "") +
        input("name", ui("Title"), derived ? from.title : "") +
        (await Releases.fields()) +
        `<label>${ui("Referenced artifacts (optional)")}<select multiple id="releaseAssets">${assetOptions(available)}</select></label><p>${ui("Select input versions. Publishing closes selected drafts in the original view. Sources and previous versions stay intact.")}</p>${fresh.release
          .map((r) => {
            const drafts = Object.keys(r.episodes).filter(
              (id) => fresh.drafts[r.release + "/" + id],
            );
            return `<div class="ws-box"><label class="inline"><input type="checkbox" name="parent" value="${r.release}" ${from?.release === r.release ? "checked" : ""}>${html(r.title)} · ${r.release}</label>
 ${drafts.map((id) => `<label class="inline"><input type="checkbox" name="draft" value="${r.release}/${id}" ${from?.release === r.release ? "checked" : ""}>${ui("Draft v")}${fresh.drafts[r.release + "/" + id]} · ${html(r.episodes[id].title)}</label>`).join("")}</div>`;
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
        if (!parents.length) throw Error(ui("Select an input."));
        const drafts: Record<string, number> = {};
        for (const chosen of checked("draft")) {
          const [ref, id] = chosen.split("/");
          if (!parents.includes(ref))
            throw Error(ui("Select the input version for this draft."));
          drafts[id] = fresh.drafts[chosen];
        }
        const old = fresh.dataset.find((d) => d.dataset === dataset);
        if (old && old.dataset !== from?.dataset)
          throw Error(
            ui("Publish another version from the original combined dataset."),
          );
        const result = await api<Release>("derive", {
          dataset,
          title: value("name"),
          parents,
          ...Releases.options(),
          drafts,
          artifacts: [
            ...node<HTMLSelectElement>("#releaseAssets").selectedOptions,
          ].map((o) => o.value),
          previous: old?.version ?? 0,
        });
        go("data/" + result.release);
      },
      ui("Publish release"),
    );
  }
  function notes() {
    return info.draft.notes ?? info.annotations;
  }
  const kind = (v: string) => (v === "caption" ? ui("Caption") : ui("Subtask"));
  let filter = "all";
  async function saveNotes(list: Note[] | null) {
    const hadNotes = !!notes().length;
    info.draft = await api<Draft>("draft", {
      ...selection(),
      notes: list,
      previous: info.draft.revision,
    });
    dialog.close();
    filter = "all";
    renderNotes();
    if (hadNotes !== !!notes().length) {
      const baseline = info.layouts[active.name].find(
        (l) => l.revision === active.revision,
      );
      if (!active.revision) info.layouts[active.name][0] = defaultLayout();
      active = visibleLayout(active);
      if (notes().length && !Dock.leaves(active.tree).includes("notes")) {
        active.tree =
          baseline && Dock.leaves(baseline.tree).includes("notes")
            ? visibleLayout(baseline).tree
            : Dock.split(active.tree, "notes", "x", 0.72);
        // The first explicit annotation opens a pane, like adding it by hand.
        // Preserve historical layouts and avoid persisting temporary previews.
        if (
          active.revision &&
          !Live.temporary() &&
          baseline &&
          baseline === info.layouts[active.name].at(-1) &&
          !Dock.leaves(baseline.tree).includes("notes")
        )
          await commit(active.tree, active.name, currentLayout());
      }
      paint();
    }
    controls();
    follow();
  }
  function editNote(id = -1) {
    const n = notes()[id] ?? { start: i, end: i, type: "subtask", text: "" };
    modal(
      id < 0 ? ui("Add annotation") : ui("Edit annotation"),
      `<label>${ui("Type")}<select id="nt">${opt("subtask", ui("Subtask")) + opt("caption", ui("Caption"), n.type === "caption")}</select></label>${input("begin", ui("First row"), String(n.start)) + input("last", ui("Last row (inclusive)"), String(n.end))}<label>${ui("Text")}<textarea id="words" maxlength="4096">${html(n.text)}</textarea></label>${id < 0 ? "" : btn("deleteNote", ui("Delete from draft"))}`,
      async () => {
        if (!/^\d+$/.test(value("begin")) || !/^\d+$/.test(value("last")))
          throw Error(ui("Row numbers must be nonnegative integers."));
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
      ui("Save draft"),
    );
    if (id >= 0)
      click("deleteNote", () => saveNotes(notes().filter((_, j) => j !== id)));
  }
  function confirmDiscard() {
    modal(
      ui("Discard this draft?"),
      `<p>${ui("This restores the published annotations.")}</p>`,
      () => saveNotes(null),
      ui("Discard"),
    );
  }
  function renderNotes() {
    if (filter !== "all" && !notes().some((note) => note.type === filter))
      filter = "all";
    const visible = notes()
      .map((item, id) => ({ item, id }))
      .sort((a, b) => a.item.start - b.item.start)
      .filter((x) => filter === "all" || x.item.type === filter);
    panels.notes.innerHTML = `<div class="ws-tools"><select id="noteType" ${new Set(notes().map((note) => note.type)).size < 2 ? "hidden" : ""}>${opt("all", ui("All annotations")) + opt("subtask", ui("Subtask")) + opt("caption", ui("Caption"))}</select>${btn("addNote", ui("＋ Add"))}</div>
 <div class="ws-lines">${visible.map(({ item, id }) => `<div class="ws-entry ${item.type}" data-note="${id}"><button id="jump${id}"><small>${kind(item.type)}　#${item.start} – ${item.end}</small>${html(item.text)}</button>${btn("edit" + id, ui("Edit"))}</div>`).join("") || `<p>${ui("Add annotations for this interval.")}</p>`}</div>
 <div class="ws-tools"><small>${info.draft.notes ? ui("Draft v") + info.draft.revision : ui("Published")}</small>${info.draft.notes ? btn("discard", ui("Discard")) : ""}</div>`;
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
    if (info.draft.notes) click("discard", confirmDiscard);
    node("#noteTrack").hidden = !notes().length;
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
  let track: ReturnType<typeof Streams.inspector>;
  function follow() {
    if (!e || !info) return;
    if (!stash.contains(panels.streams)) track?.update(i);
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
  function availablePanels() {
    return Dock.available(current(), notes().length > 0);
  }
  function visibleLayout(layout: Layout): Layout {
    const choices = availablePanels();
    return {
      ...layout,
      tree: Dock.visibleTree(layout.tree, choices) ?? Dock.autoLayout(choices),
    };
  }
  function defaultLayout(): Layout {
    return {
      tree: Dock.autoLayout(availablePanels()),
      revision: 0,
      name: "Default view",
      axis: 0,
      author: "RobotOps",
      created: "",
    };
  }
  let writing = false;
  Preferences.canReload = () => !writing && !pendingSettings;
  // Coalesce picker changes during a slow SSH save, retaining the new
  // revision as the optimistic lock for the final selection.
  let pendingSettings: Layout | null = null;
  function currentLayout(): Layout {
    const charts = Signals.settings();
    const primary = charts.signal?.series[0];
    return {
      ...active,
      ...track?.settings(),
      camera: $("camera").value || null,
      signal: primary?.signal ?? null,
      axis: primary?.axis ?? 0,
      charts,
    };
  }
  async function commit(
    tree: Tree,
    name = active.name,
    settings = active,
    picker = false,
  ) {
    if (Live.temporary() && name === active.name && (picker || !dialog.open)) {
      active = { ...settings, tree };
      if (!picker) paint();
      return;
    }
    if (writing) {
      if (picker) {
        pendingSettings = settings;
        return;
      }
      toast(ui("Saving. Try again when complete."));
      return;
    }
    const revision = name === active.name ? active.revision : 0;
    if (
      name === active.name &&
      revision !== info.layouts[active.name].at(-1)!.revision
    ) {
      toast(ui("Save historical layouts under a new name."));
      paint();
      return;
    }
    writing = true;
    node<HTMLSelectElement>("#layoutPick").disabled = true;
    const status = node("#saved");
    status.textContent = ui("Saving…");
    try {
      const next = await api<Layout>("layout", {
        ...selection(),
        name,
        previous: revision,
        tree,
        camera: settings.camera ?? null,
        signal: settings.signal ?? null,
        axis: settings.axis,
        charts: settings.charts ?? {},
        stream: settings.stream ?? null,
        reference: settings.reference ?? 0,
        author: "local",
      });
      if (!Object.hasOwn(info.layouts, name))
        Object.defineProperty(info.layouts, name, {
          value: [],
          enumerable: true,
        });
      info.layouts[name].push(next);
      if (!picker) dialog.close();
      const queued = pendingSettings;
      pendingSettings = null;
      use(next, !picker, !queued && !picker);
      if (queued) {
        queueMicrotask(() => void commit(next.tree, next.name, queued, true));
      }
    } catch (err) {
      pendingSettings = null;
      status.textContent = ui("Save failed");
      paint();
      fail(err);
    } finally {
      writing = false;
      node<HTMLSelectElement>("#layoutPick").disabled = false;
      if (navigateAfterSave) queueMicrotask(navigate);
    }
  }
  function use(l: Layout, rebuild = true, apply = true) {
    Live.reset();
    active = visibleLayout(l);
    const recent = index.recent[release.release],
      name = l.revision ? l.name : null;
    if (recent?.episode !== eid || recent.name !== name) {
      index.recent[release.release] = { episode: eid, name };
      void api("select", { ...selection(), name }).catch(fail);
    }
    controls();
    if (rebuild) paint();
    if (!apply) return;
    track?.restore(l.stream, l.reference);
    const camera = l.camera || $("camera").options[0]?.value;
    if (camera && $("camera").value !== camera) {
      $("camera").value = camera;
      cameras();
      if (scene && lenses.length) lensOptions();
      requestPhotos(i);
    }
    Signals.restore(l.charts ?? {}, l.signal, l.axis);
    graph();
    render();
  }
  function controls() {
    const single = Object.keys(release.episodes).length === 1;
    const empty = notes().length === 0;
    toolbar.innerHTML = `${single ? `<strong class="episode-name" title="${html(release.episodes[eid].title)}">${html(release.episodes[eid].title)}</strong>` : ""}<select id="episodePick" ${single ? "hidden" : ""} aria-label="${ui("Episode")}">${Object.entries(
      release.episodes,
    )
      .map(([id, v]) => opt(id, v.title, id === eid))
      .join("")}</select>
 <select id="layoutPick" ${Object.keys(info.layouts).length === 1 ? "hidden" : ""} aria-label="${ui("View layout")}">${Object.keys(
   info.layouts,
 )
   .map((k) =>
     opt(
       k,
       info.layouts[k].at(-1)?.revision === 0 ? ui("Default view") : k,
       k === active.name,
     ),
   )
   .join(
     "",
   )}</select>${btn("viewSourcesOpen", tr("Sources", "소스"))}${btn("clone", ui("＋ New layout"))}${active.revision ? btn("past", ui("History v") + active.revision) : ""}
 <span id="saved">${active.revision ? ui("✓ Saved") : ui("Auto layout")}</span><span class="space"></span>${empty ? btn("annotate", ui("Add annotation")) : ""}${empty && info.draft.notes ? btn("discardEmpty", ui("Discard")) : ""}${info.draft.notes ? btn("publish", ui("Create release")) : ""}`;
    if (empty) click("annotate", () => editNote());
    if (empty && info.draft.notes) click("discardEmpty", confirmDiscard);
    node("#episodePick").onchange = () =>
      go("data/" + release.release + "/" + value("episodePick"));
    node("#layoutPick").onchange = () =>
      use(info.layouts[value("layoutPick")].at(-1)!);
    click("viewSourcesOpen", () =>
      Views.edit([Views.recording(release.release, eid)]),
    );
    click("clone", () =>
      modal(ui("New layout"), input("viewName", ui("Name")), () =>
        commit(active.tree, value("viewName"), currentLayout()),
      ),
    );
    if (active.revision)
      click("past", () => {
        const versions = info.layouts[active.name];
        modal(
          ui("Layout history"),
          versions
            .slice()
            .reverse()
            .map(
              (l) =>
                `<div class="ws-row">${chip("v" + l.revision)} ${html(l.author)} ${timestamp(l.created)}${btn("restore" + l.revision, ui("Restore this layout"))}</div>`,
            )
            .join("") + pre(active),
        );
        versions.forEach((l) =>
          click("restore" + l.revision, () => commit(l.tree, active.name, l)),
        );
      });
    if (info.draft.notes) click("publish", () => compose(release));
    Dock.panelButton(
      toolbar,
      () => active.tree,
      availablePanels(),
      (tree) => void commit(tree),
    );
  }

  function paint() {
    Dock.mount(
      board,
      active.tree,
      panels,
      stash,
      (tree) => void commit(tree),
      follow,
    );
  }

  async function viewer() {
    const r = release;
    shell(r.title, "", tabs(false), true);
    const stage = node(".ws-wide");
    toolbar.id = "workspaceTools";
    toolbar.classList.add("ws-tools");
    toolbar.replaceChildren();
    board.replaceChildren(el("p", ui("Verifying release against sources…")));
    stage.append(toolbar, board, $("error"), deck);
    if (!document.getElementById("noteTrack"))
      deck.insertBefore(el("div"), $("scrub")).id = "noteTrack";

    const id = "ws:" + r.release + ":" + eid;
    const query = new URLSearchParams(location.hash.split("?")[1] || "");
    const previous = query.has("row") ? Number(query.get("row")) : null;
    const { signal } = routeController;
    await choose(id, previous, null, null, signal);
    signal.throwIfAborted();
    if (!e || e.id !== id)
      throw Error($("error").textContent || ui("Could not open recording."));
    if (!e.workspace) throw Error("No pinned selection");
    track = Streams.inspector(
      panels.streams,
      e.streams || [],
      n,
      (s, row, reference) =>
        api("primitive", {
          ...selection(),
          name: s.name,
          row,
          reference,
          limit: 4096,
        }),
    );
    info = { ...e.workspace, frames: e.t.length };
    if (
      previous !== null &&
      (!Number.isInteger(previous) || previous < 0 || previous >= info.frames)
    )
      throw Error(ui("Check the row range."));
    $("region").hidden = true;
    panels.image.append(caption);
    if (!availablePanels().length) {
      board.replaceChildren(
        el(
          "p",
          tr(
            "No displayable data in this recording.",
            "표시할 데이터가 없습니다.",
          ),
        ),
      );
      deck.hidden = true;
      return;
    }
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
    if (requested && !picked) throw Error(ui("Layout not found."));
    const version = query.get("revision");
    if (version) {
      const entry =
        picked &&
        info.layouts[picked.name].find((v) => v.revision === Number(version));
      if (!requested || !entry) throw Error(ui("Layout revision not found."));
      use(entry);
      toast(ui("Historical layout. Save a copy to edit it."));
    }
    if (!version) use(picked ?? versions[0]);
    restoreView(info.viewport);
    renderNotes();
    follow();
    const saveSettings = () =>
      void commit(active.tree, active.name, currentLayout(), true);
    Live.attach({
      tree: () => active.tree,
      get available() {
        return availablePanels();
      },
      update: (tree) => {
        active = { ...currentLayout(), tree };
        paint();
      },
      busy: () => writing || !!pendingSettings,
      layout: () => [active.name, active.revision],
      status: (temporary) => {
        if (temporary) active = currentLayout();
        else
          active = visibleLayout(
            info.layouts[active.name].find(
              (l) => l.revision === active.revision,
            ) ?? active,
          );
        node("#saved").textContent = temporary
          ? tr("Preview", "미리보기")
          : active.revision
            ? ui("✓ Saved")
            : ui("Auto layout");
      },
    });
    mounted = true;
    lastPayload = "";
    rememberRow();
    const tick = window.setInterval(rememberRow, 1500);
    signal.addEventListener("abort", () => window.clearInterval(tick), {
      once: true,
    });
    let debounce = 0;
    const schedule = () => {
      window.clearTimeout(debounce);
      debounce = window.setTimeout(rememberRow, 250);
    };
    for (const type of [
      "change",
      "pointerup",
      "wheel",
      "viewport-change",
      "workspace-row",
    ])
      document.addEventListener(type, schedule, { signal, passive: true });
    signal.addEventListener("abort", () => window.clearTimeout(debounce), {
      once: true,
    });
    panels.streams.addEventListener("stream-settings", saveSettings, {
      signal,
    });
    $("camera").addEventListener("change", saveSettings, { signal });
    document.addEventListener("signal-settings", saveSettings, { signal });
    document.addEventListener("workspace-row", follow, { signal });
    const observer = new MutationObserver(follow);
    observer.observe($("photos"), {
      attributes: true,
      attributeFilter: ["data-frame"],
    });
    signal.addEventListener("abort", () => observer.disconnect(), {
      once: true,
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
    return `<div class="machine-stats"><div>CPU<b>${m.cpu_percent}% · ${m.cores} cores</b></div><div>${ui("Free RAM")}<b>${bytes(m.ram.available)} / ${bytes(m.ram.total)}</b></div><div>${ui("Free artifact space")}<b>${bytes(m.disk.artifacts.free)}</b></div><div>GPU<b>${gpu || ui("Unavailable details")}</b></div></div>`;
  }
  async function machines() {
    const [{ items: profiles }, { items: scopes }] = await Promise.all([
      api<{ items: Machine[] }>("machine/list"),
      api<{ items: Inventory[] }>("machine/inventory"),
    ]);
    const base = (name: string) =>
      name === "local"
        ? "workspace"
        : "workspace?machine=" + encodeURIComponent(name);
    const local = {
      machine: "local",
      host: ui("This computer"),
      enabled: true,
      connected: true,
    };
    const all = [local, ...profiles];
    shell(
      "Machines",
      `<div class="ws-row"><h1>${ui("Machines")}</h1>${btn("machineAdd", ui("＋ Add SSH machine"), "go")}</div>
    <div class="machine-grid">${all
      .map(({ machine: name, host, connected, enabled }, i) => {
        const d = scopes.find((s) => s.machine === name);
        return `<div class="ws-box"><div class="ws-row"><h2>${html(name)}</h2>${chip(!i ? "LOCAL" : connected ? ui("SSH connected") : enabled ? ui("Connect on demand") : tr("Disconnected", "연결 끊김"))}</div>
      <small>${html(host)}${d ? "　·　" + html(d.metrics.system) + "　·　v" + html(d.metrics.version) : ""}</small>
      ${d ? resources(d) : `<p>${ui("Connect to fetch metadata.")}</p>`}
      <small>${d ? (i ? ui("Cached · ") : ui("Fetched · ")) + html(new Date(d.synced).toLocaleString()) : ui("Not synced")}</small>
      <div class="ws-row">${i && enabled ? `<a href="${base(name)}">${ui("Open workspace ↗")}</a>` : "<span></span>"}${i && enabled ? btn("off" + i, ui("Disconnect")) : ""}${btn("sync" + i, enabled ? ui("Refresh status") : ui("Connect"), enabled ? "" : "go")}</div></div>`;
      })
      .join("")}</div>
    <div class="ws-row"><h2>${ui("Search across machines")}</h2><select id="machineFilter">${opt("", ui("All types"))}${["Project", "Release", "Run", "Artifact"].map((t) => opt(t, t)).join("")}</select><input type="search" id="machineSearch" placeholder="${ui("Machine, ID, name or tag")}" aria-label="${ui("Search across machines")}"></div>
    <p>${ui("Remote results reflect the last sync. Verification and editing run on the owning machine.")}</p><div id="machineRows"></div>`,
    );
    Directory.status(profiles);
    click("machineAdd", () =>
      modal(
        ui("Add SSH machine"),
        input("machineName", ui("Machine ID")) +
          input("machineHost", ui("Existing SSH alias")) +
          `<p>${ui("Requires a trusted host key and noninteractive SSH login. Install the same robotctl version on the remote PATH. Set custom paths with robotctl machine add.")}</p>`,
        async () => {
          await api("machine/add", {
            machine: value("machineName"),
            host: value("machineHost"),
          });
          void navigate();
        },
        ui("Register"),
      ),
    );
    all.forEach(({ machine, enabled }, i) => {
      const act = async (action: string) => {
        if (i) {
          toast(machine + ui(" · Requesting…"));
          await api("machine/" + action, { machine });
          notice.textContent = "";
        }
        void navigate();
      };
      click("sync" + i, () => act(enabled ? "sync" : "connect"));
      if (i && enabled) {
        click("off" + i, () => act("disconnect"));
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
            ![s.machine, title, desc, path]
              .join(" ")
              .toLowerCase()
              .includes(query)
          )
            return;
          const body = `${chip(s.machine)}<div><b>${html(title)}</b><small>${kind}　·　${html(desc)}</small></div>`;
          rows.push(
            live
              ? `<a class="ws-item" href="${html(base(s.machine) + "#" + path)}">${body}<span>${ui("Open　›")}</span></a>`
              : `<div class="ws-box ws-item">${body}<span>${ui("Cache")}</span></div>`,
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
            "project/" + r.project + "/runs/" + r.run,
          ),
        );
        s.artifact.forEach((a) =>
          add(
            "Artifact",
            a.name + " · v" + a.version,
            [a.project, a.run, bytes(a.bytes), ...a.tags]
              .filter(Boolean)
              .join(" / "),
            "project/" + a.project + "/artifacts/" + a.artifact,
          ),
        );
      }
      node("#machineRows").innerHTML =
        rows.join("") || `<p>${ui("Nothing to display.")}</p>`;
    }
    node("#machineSearch").oninput = draw;
    node("#machineFilter").onchange = draw;
    draw();
  }

  namespace Releases {
    type Entry = {
      release: string;
      title: string;
      status: string;
      source: boolean;
      bytes: number;
      created: string;
      expires: string | null;
      last_used: string | null;
      days: number | null;
      previous: number;
      parents: string[];
      episodes: number;
      pinned: boolean;
      pending?: boolean;
      blocked?: string[];
      removed_bytes?: number;
    };
    type Policy = { days: number; agent_days: number };
    type Notice = {
      id: string;
      kind: string;
      read: boolean;
      release: string;
      expires: string | null;
      bytes: number;
    };
    type Inbox = { unread: number; items: Notice[] };
    const tr = (en: string, ko: string) => (isKorean ? ko : en);
    const host = () => remoteMachine || ui("Local");
    const date = (v: string | null) =>
      v
        ? new Date(v).toLocaleDateString(isKorean ? "ko-KR" : "en-GB", {
            day: "numeric",
            month: "short",
            year: "numeric",
          })
        : "—";
    const labels: Record<string, string> = {
      active: tr("Active", "사용 중"),
      soon: tr("Due within 3 days", "3일 내 만료"),
      expired: tr("Expired", "만료됨"),
      pinned: tr("Pinned", "보호됨"),
      deleted: tr("Deleted", "삭제됨"),
      pending: tr("Review interrupted deletion", "중단된 삭제 검토"),
      offline: tr("Storage unavailable", "저장소 연결 확인"),
      "low-space": tr("Low disk space", "저장 공간 부족"),
    };
    const state = (r: Entry) =>
      `<span class="life-status ${r.pending ? "pending" : html(r.status)}">${html(labels[r.pending ? "pending" : r.status])}</span>`;
    const policy = () => api<Policy>("release-defaults");
    const body = (r: Entry) => ({ release: r.release });
    const reload = () => void navigate();
    const stored = (r: Entry) =>
      r.bytes || r.status === "offline" || r.pending
        ? bytes(r.bytes)
        : tr("Source reference · no ZIP", "원본 참조 · ZIP 없음");
    const times = (r: Entry) =>
      `<p>${tr("Created", "생성")} ${date(r.created)}　·　${tr("Last use", "최근 사용")} ${date(r.last_used)}　·　${tr("Expires", "만료")} ${date(r.expires)}</p>`;
    export function controls(aggregate = false) {
      const [path, args] = location.hash.slice(1).split("?");
      const current = path || "datasets";
      const selected = new URLSearchParams(args).get("scope");
      const filter = selected ? "?scope=" + encodeURIComponent(selected) : "";
      const tab = (key: string, title: string) =>
        link(
          key + (key === "datasets" || key === "sources" ? filter : ""),
          title,
          current === key ? "on" : "",
        );
      return `<div class="life-nav">${tab("datasets", tr("All", "전체"))}${tab("sources", tr("Sources", "원본"))}${tab("releases", tr("Releases", "릴리스"))}${tab("cleanup", tr("Cleanup", "정리"))}${tab("history", tr("Deleted", "삭제 기록"))}${aggregate ? "" : `<select id="lifeHost" aria-label="Machine">${opt(remoteMachine || "", host())}</select>`}</div>`;
    }
    export async function machines() {
      const picker = node<HTMLSelectElement>("#lifeHost");
      const profiles = await api<{ items: Machine[] }>("machine/list");
      picker.innerHTML =
        opt("", ui("Local"), !remoteMachine) +
        profiles.items
          .filter((x) => x.enabled)
          .map((x) => opt(x.machine, x.machine, remoteMachine === x.machine))
          .join("");
      picker.hidden = picker.options.length < 2;
      picker.onchange = () =>
        location.assign(
          "workspace" +
            (picker.value
              ? "?machine=" + encodeURIComponent(picker.value)
              : "") +
            location.hash,
        );
    }
    export async function fields() {
      const p = await optional(policy());
      if (!p) return "";
      return (
        input(
          "lifeTTL",
          tr(
            "Keep for idle days (7d), until YYYY-MM-DD, or forever",
            "미사용 기한(7d), 만료일(YYYY-MM-DD) 또는 forever",
          ),
          p.days + "d",
        ) +
        `<details><summary>${tr("Optional time window", "시간 구간 선택")}</summary><div class="ws-row">${input("lifeFrom", tr("Start (s)", "시작(초)"), "0") + input("lifeTo", tr("End (s, exclusive)", "끝(초, 미포함)"))}</div></details>`
      );
    }
    export function options() {
      if (!node("#lifeTTL")) return {};
      return {
        ttl: value("lifeTTL"),
        ...(value("lifeTo")
          ? {
              window: {
                start_s: Number(value("lifeFrom")),
                end_s: Number(value("lifeTo")),
              },
            }
          : {}),
      };
    }
    export async function defaults() {
      const p = await policy();
      modal(
        tr("Release defaults", "릴리스 기본 설정"),
        input("humanDays", tr("Idle days", "미사용 일수"), String(p.days)) +
          input(
            "agentDays",
            tr("MCP idle days", "MCP 미사용 일수"),
            String(p.agent_days),
          ) +
          `<p>${tr("Applies to new releases on this machine. Expiration only creates a reminder.", "이 머신의 새 릴리스에 적용합니다. 만료 시 알림만 보냅니다.")}</p>`,
        async () => {
          await api("set-defaults", {
            days: Number(value("humanDays")),
            agent_days: Number(value("agentDays")),
          });
          dialog.close();
        },
      );
    }
    async function review(r: Entry) {
      const plan = await api<{
        projects: string[];
        views?: string[];
        blocked: string[];
        bytes: number;
        token: string;
      }>("delete-plan", body(r));
      const text = `<p>${html(host())}　·　${html(r.release)}　·　${bytes(plan.bytes)}</p>${plan.views ? `<p>${tr("Affected views", "영향받는 뷰")} · ${html(plan.views.join(", "))}</p>` : ""}`;
      if (plan.blocked.length)
        return modal(tr("Protected", "보호됨"), text + pre(plan.blocked));
      modal(
        tr("Review deletion", "삭제 검토"),
        text +
          `<p>${tr("Remove this release and its managed ZIP only. Source data, exports, other releases and run history stay intact. Rebuilding requires unchanged inputs.", "이 릴리스와 전용 ZIP만 삭제합니다. 원본, 내보낸 파일, 다른 릴리스와 실행 기록은 유지됩니다. 다시 생성하려면 입력이 그대로 있어야 합니다.")}</p>${plan.projects.length ? `<p>${tr("Unlink projects", "연결 해제할 프로젝트")} · ${html(plan.projects.join(", "))}</p>` : ""}` +
          input(
            "lifeConfirm",
            tr("Type the exact release ID", "릴리스 ID를 정확히 입력"),
          ),
        async () => {
          await api("delete-release", {
            ...body(r),
            token: plan.token,
            confirm: value("lifeConfirm"),
          });
          go("history");
        },
        tr("Confirm deletion", "삭제 확정"),
      );
      const field = node<HTMLInputElement>("#lifeConfirm"),
        ok = node<HTMLButtonElement>("#confirm");
      ok.disabled = true;
      ok.className = "life-danger";
      field.oninput = () => {
        ok.disabled = field.value !== r.release;
      };
      field.focus();
    }
    async function manage(ref: string) {
      const r = await api<Entry>("release-info", { release: ref });
      if (r.pending) return review(r);
      if (r.status === "deleted") {
        modal(
          tr("Recreate as a new version", "새 버전으로 다시 생성"),
          `<p>${html(ref)} · ${html(r.parents.join(", "))}</p><p>${tr("All pinned inputs must pass verification. The old release stays deleted.", "고정한 입력을 모두 검증한 후 새 버전으로 생성합니다. 이전 버전은 삭제 상태로 유지됩니다.")}</p>`,
          async () => {
            const next = await api<Release>("recreate", {
              ...body(r),
              previous: r.previous,
            });
            go("data/" + next.release);
          },
          tr("Recreate", "다시 생성"),
        );
        return;
      }
      modal(
        ref,
        `<div class="ws-row">${state(r)} ${chip(host())} ${chip(stored(r))}</div>${times(r)}<p>${tr("Inputs", "입력")} · ${html(r.parents.join(", "))}</p><div class="ws-row">${btn("lifePolicy", tr("Change retention", "기한 변경"))}${r.pinned ? "" : btn("lifePin", tr("Pin", "보호")) + btn("lifeExtend", tr("Extend 30 days", "30일 연장")) + btn("lifeExpire", tr("Expire now", "지금 만료"))}</div><hr><p>${tr("Keep a private ZIP beside the first source, or export an independent copy on this machine. Decoded frames can use more space than video.", "첫 원본 옆에 전용 ZIP을 보관하거나 이 머신에 독립된 사본을 내보냅니다. 프레임은 동영상보다 용량이 커질 수 있습니다.")}</p><div class="ws-row">${btn("lifePack", r.bytes ? tr("Check ZIP", "ZIP 확인") : tr("Store ZIP", "ZIP 보관"))}${btn("lifeCopy", tr("Export ZIP", "ZIP 내보내기"))}${btn("lifeRecipe", tr("Recipe", "레시피"))}</div>${r.pinned ? "" : btn("lifeDelete", tr("Review deletion…", "삭제 검토…"), "life-danger")}`,
      );
      const change = async (operation: string, options: object = {}) => {
        await api("retention", { ...body(r), operation, ...options });
        reload();
      };
      if (!r.pinned) {
        click("lifePin", () => change("pin"));
        click("lifeExtend", () => change("extend", { days: 30 }));
        click("lifeExpire", () => change("expire"));
        click("lifeDelete", () => review(r));
      }
      click("lifePolicy", () =>
        modal(
          tr("Retention", "보관 기한"),
          input(
            "lifeTTL",
            tr(
              "Idle days, YYYY-MM-DD (UTC), or forever",
              "미사용 일수, YYYY-MM-DD (UTC) 또는 forever",
            ),
            r.days ? r.days + "d" : "30d",
          ),
          () => change("set", { ttl: value("lifeTTL") }),
        ),
      );
      click("lifePack", async () => {
        await api("materialize", body(r));
        reload();
      });
      click("lifeCopy", async () => {
        const out = await api<{ name: string; bytes: number; sha256: string }>(
          "export-copy",
          body(r),
        );
        modal(
          tr("Exported beside first source", "첫 원본 옆에 내보냈습니다"),
          pre(out),
        );
      });
      click("lifeRecipe", async () => {
        const doc = await api("release-recipe", body(r));
        const a = document.createElement("a");
        a.href = URL.createObjectURL(
          new Blob([JSON.stringify(doc, null, 2)], {
            type: "application/json",
          }),
        );
        a.download = ref + ".json";
        a.click();
        window.setTimeout(() => URL.revokeObjectURL(a.href), 30000);
      });
    }
    export async function page(route: string) {
      const history = route === "history",
        cleanup = route === "cleanup";
      const rows = cleanup
        ? (await api<{ items: Entry[] }>("cleanup")).items
        : (await api<Entry[]>("release-list", { deleted: history }))
            .filter((r) => !r.source)
            .reverse();
      const total = rows.reduce(
        (n, r) => n + (r.blocked?.length ? 0 : r.bytes),
        0,
      );
      const heading = history
        ? tr("Deletion history", "삭제 기록")
        : cleanup
          ? tr("Review expired releases", "만료 릴리스 검토")
          : tr("Workspace releases", "워크스페이스 릴리스");
      shell(
        history
          ? tr("Deleted", "삭제 기록")
          : cleanup
            ? tr("Cleanup", "정리")
            : ui("Releases"),
        `<div class="ws-row"><h1>${heading}</h1>${history || cleanup ? "" : btn("compose", ui("＋ Create release"), "go")}</div>${controls()}<div class="ws-row"><p>${html(host())}　·　${rows.length} ${tr("versions", "개 버전")} ${history ? "" : "　·　" + bytes(total) + " " + (cleanup ? tr("to review", "검토 대상") : tr("in managed ZIPs", "관리 ZIP 용량"))}</p>${btn("lifeSettings", tr("Retention defaults", "보관 기본값"))}</div><p>${history ? tr("Recipes are kept. Recreate from verified inputs when available.", "레시피를 보존합니다. 입력을 검증할 수 있으면 다시 생성할 수 있습니다.") : tr("Expiration prompts a review. Nothing is deleted automatically.", "만료 시 검토를 요청합니다. 자동으로 삭제하지 않습니다.")}</p>${rows.map((r, i) => `<div class="life-entry"><div>${history ? html(r.release) : link("data/" + r.release, r.title)} ${history ? "" : chip(r.release)}${times(r)}${r.blocked?.length ? `<small>${html(r.blocked.join(", "))}</small>` : ""}</div>${state(r)}<span>${history ? bytes(r.removed_bytes ?? r.bytes) : stored(r)}</span>${btn("manage" + i, r.pending ? tr("Review", "검토") : history ? tr("Recreate", "다시 생성") : tr("Manage", "관리"))}</div>`).join("") || `<div class="ws-box">${ui("Nothing to display.")}</div>`}`,
        "",
        false,
        [datasetRoot],
      );
      rows.forEach((r, i) => click("manage" + i, () => manage(r.release)));
      if (!history && !cleanup) click("compose", () => compose());
      click("lifeSettings", defaults);
      await machines();
    }
    async function inbox() {
      const result = await api<Inbox>("notifications");
      const groups = [...new Set(result.items.map((x) => x.kind))];
      const unread = result.items.filter((n) => !n.read);
      modal(
        tr("Notifications", "알림"),
        link("tasks", tr("Task history", "작업 기록") + "　›") +
          (groups
            .map(
              (g) =>
                `<h2>${html(labels[g])}</h2>${result.items
                  .filter((x) => x.kind === g)
                  .map(
                    (x) =>
                      `<div class="ws-row"><b>${x.read ? "" : "● "}${html(x.release)}</b>${date(x.expires)} ${bytes(x.bytes)} ${btn("notice" + x.id, tr("Review", "검토"))}</div>`,
                  )
                  .join("")}`,
            )
            .join("") || `<p>${ui("Nothing to display.")}</p>`),
        unread.length
          ? async () => {
              await api("mark-read", {
                ids: unread.slice(0, 1000).map((n) => n.id),
              });
              dialog.close();
              await badge();
            }
          : undefined,
        tr("Mark as read", "읽음 처리"),
      );
      result.items.forEach((x) =>
        click("notice" + x.id, () => manage(x.release)),
      );
    }
    async function badge() {
      const b = node("#lifeAlerts");
      const result = await api<Inbox>("notifications");
      if (!b?.isConnected) return;
      b.textContent =
        tr("Alerts", "알림") + (result.unread ? " · " + result.unread : "");
      b.classList.toggle("life-unread", !!result.unread);
    }
    export function attach() {
      click("lifeAlerts", inbox);
      if (node("#manageRelease"))
        click("manageRelease", () => manage(release.release));
      const button = node("#lifeAlerts");
      void badge().catch((err) => {
        if (!cancelled(err)) button.hidden = true;
      });
    }
    export function refresh() {
      if (!document.hidden && node("#lifeAlerts")) void badge().catch(() => {});
    }
  }

  window.setInterval(Releases.refresh, 60000);
  function initialize() {
    const home = node(".frame");
    document.title = "RobotOps Workspace";
    stash.hidden = true;
    home.hidden = true;
    home.style.display = "none";
    node("header").style.display = "none";
    dialog.onclose = () => {
      if (!dialog.open) dialog.replaceChildren();
    };
    document.body.append(app, stash, dialog, notice);
    stash.append(...Object.values(panels));
  }
  async function start() {
    if (!location.hash) {
      const saved = await optional(api<Resume>("viewer-state"));
      // Give the initial directory a stable address. Back must not re-run resume.
      if (!saved?.last) {
        history.replaceState(history.state, "", "#datasets");
        routeKey = location.hash;
        return datasets();
      }
      index = await api<Index>("list");
      const v = saved?.viewer;
      const r = index.release.find((x) => x.release === v?.release);
      const target =
        saved?.last === "project" &&
        index.project.some((p) => p.project === saved.project)
          ? "project/" + saved.project
          : saved?.last === "viewer" &&
              v &&
              r?.digest === v.digest &&
              Object.hasOwn(r.episodes, v.episode)
            ? "data/" + v.release + "/" + v.episode
            : "";
      history.replaceState(history.state, "", "#" + (target || "datasets"));
      routeKey = location.hash;
    }
    const [route, id, ep] = location.hash.slice(1).split("?")[0].split("/");
    if (remoteMachine && ["machines", "models", "docs"].includes(route)) {
      location.replace("workspace#" + route);
      return;
    }
    if (route === "models") {
      shell(LocalSettings.modelTitle, '<section id="modelSettings"></section>');
      LocalSettings.models(node("#modelSettings"), api, bytes);
      return;
    }
    if (route === "docs") {
      shell(LocalSettings.docsTitle, '<section id="commandDocs"></section>');
      await LocalSettings.docs(node("#commandDocs"), api);
      return;
    }
    if (route === "usage") {
      shell(AIUsage.title, '<div id="usageView"></div>');
      AIUsage.attach(node("#usageView"), routeController.signal, api);
      return;
    }
    if (route === "tasks") {
      notice.textContent = "";
      shell(
        WorkspaceTasks.title,
        `<h1>${WorkspaceTasks.heading}</h1><p>${WorkspaceTasks.description}</p><section id="taskList" aria-live="polite"></section>`,
      );
      return;
    }
    if (route === "machines") return machines();
    if (["releases", "history", "cleanup"].includes(route))
      return Releases.page(route);
    if (route === "appearance" || route === "settings") {
      shell(
        ui("Settings"),
        `<h1>${ui("Language and appearance")}</h1><div id="appearance"></div>`,
      );
      Preferences.embed(node("#appearance"), routeController.signal);
      return;
    }
    if (route === "storage") {
      const [paths, loaders] = await Promise.all([
        api<Record<string, string>>("settings"),
        optional(api<{ loaders: unknown[] }>("loaders")),
      ]);
      shell(
        ui("Settings"),
        `<div class="ws-row"><h1>${ui("Storage")}</h1>${btn("lifeSettings", tr("Release defaults", "릴리스 보관 설정"))}</div>
        <section id="storageUsage"></section>
        <details class="ws-box"><summary>${tr("Storage paths", "저장 경로")}</summary>${pre(paths)}</details>
        ${loaders?.loaders.length ? `<details class="ws-box"><summary>${ui("Dataset loaders")} · ${loaders.loaders.length}</summary>${pre(loaders)}</details>` : ""}`,
      );
      click("lifeSettings", Releases.defaults);
      const storage = node("#storageUsage");
      const [usage, gc] = await Promise.all([
        assetApi<{
          logical_bytes: number;
          unique_bytes: number;
          deduplicated_bytes: number;
        }>("usage"),
        assetApi<{ candidates: string[]; reclaimable_bytes: number }>("gc"),
      ]);
      const items = gc.candidates.length ? await assets() : [];
      storage.innerHTML = `<div class="ws-box asset-usage">${[
        [ui("Logical size"), bytes(usage.logical_bytes)],
        [ui("Unique bytes"), bytes(usage.unique_bytes)],
        [ui("Deduplicated"), bytes(usage.deduplicated_bytes)],
      ]
        .map(([l, n]) => `<div><small>${l}</small><b>${n}</b></div>`)
        .join("")}</div>
${gc.candidates.length ? `    <details class="ws-box"><summary>${ui("Cleanup candidates")}　${gc.candidates.length}${ui(" ·")} ${bytes(gc.reclaimable_bytes)}</summary><p>${ui("Only unreferenced temporary and cache entries are counted. No files are deleted.")}</p>${badgeList(gc.candidates, items)}</details>` : ""}`;
      return;
    }
    if (route === "projects" || (route === "project" && !id)) return projects();
    if (route === "datasets" || route === "sources") return datasets();
    if (route === "artifacts") return globalResults();
    // Episode membership is immutable. The episode endpoint revalidates the
    // release and returns live drafts and layouts even when the index is reused.
    if (route !== "data" || !index?.release.some((r) => r.release === id))
      index = await api<Index>("list");
    if (route === "viewer") {
      shell(ui("Viewer"), "", "", true);
      toolbar.id = "workspaceTools";
      toolbar.classList.add("ws-tools");
      toolbar.replaceChildren();
      board.replaceChildren(el("p", tr("Checking sources…", "소스 확인 중…")));
      node(".ws-wide").append(toolbar, board, $("error"), deck);
      const noteTrack = document.getElementById("noteTrack");
      if (noteTrack) noteTrack.hidden = true;
      try {
        await Views.mount(id, ep, routeController.signal, {
          panels,
          board,
          stash,
          deck,
          tools: toolbar,
        });
      } catch (error) {
        if (cancelled(error)) return;
        Live.loadError();
        detach();
        shell(
          ui("Viewer"),
          `<div class="ws-box"><h2>${tr("Could not open view", "뷰를 열 수 없습니다")}</h2><p>${html(error)}</p>${btn("viewLibrary", Views.label)}</div>`,
        );
        click("viewLibrary", Views.library);
      }
      return;
    }
    if (route === "artifact") return detail(id, ep);
    if (route === "project")
      return projectPage(id, ep, location.hash.split("/")[3]);
    if (route !== "data" && route !== "lineage") return datasets();
    release = rel(id);
    eid = ep || index.recent[id]?.episode || Object.keys(release.episodes)[0];
    if (!Object.hasOwn(release.episodes, eid))
      throw Error(ui("Invalid episode"));
    if (route === "lineage") return lineage();
    try {
      await viewer();
    } catch (error) {
      if (cancelled(error)) return;
      detach();
      shell(
        release.title,
        `<div class="ws-box"><h2>${ui("Could not open recording.")}</h2><p>${html(error)}</p>${link("lineage/" + id + "/" + eid, ui("Check sources in Lineage"))}</div>`,
        tabs(false),
      );
    }
  }
  let lastPayload = "",
    canRemember = true;
  function saveError(err: unknown) {
    if (cancelled(err)) return;
    if (
      remoteMachine &&
      /Unsupported remote operation|Unknown workspace action/.test(String(err))
    ) {
      canRemember = false;
      toast(
        isKorean
          ? "원격 RobotOps를 업데이트하면 작업 상태가 저장됩니다."
          : "Update the remote RobotOps installation to save workspace state.",
      );
      return;
    }
    fail(err);
  }
  function rememberRow() {
    if (Live.temporary() || !mounted || !e || !canRemember) return;
    const viewer: Viewport = {
      ...selection(),
      digest: release.digest,
      row: i,
      yaw: scene ? yaw : -0.78,
      pitch: scene ? pitch : 0.35,
      zoom: scene ? zoom : 1,
      space: $("lensSpace").value,
      mode: $("lensMode").value,
      depth: Number($("lensDepth").value),
      trail: $("trail").value,
      overlay: $("overlayOn").checked,
      skeleton: $("skeletonOn").checked,
      loop: $("loop").checked,
      speed: $("speed").value,
      notes: filter,
      ranges: Signals.ranges(),
    };
    const payload = JSON.stringify(viewer);
    if (lastPayload === payload) return;
    lastPayload = payload;
    void api("remember-view", { viewer }).catch((err) => {
      if (!cancelled(err) && lastPayload === payload) {
        lastPayload = "";
        saveError(err);
      }
    });
  }
  function restoreView(v?: Viewport) {
    if (v?.digest !== release.digest) v = undefined;
    $("loop").checked = v?.loop ?? false;
    $("speed").value = v?.speed ?? "1";
    $("trail").value = v?.trail ?? "30";
    $("overlayOn").checked = v?.overlay ?? true;
    $("skeletonOn").checked = v?.skeleton ?? true;
    $("lensDepth").value = String(v?.depth ?? 25);
    $("lensMode").value = v?.mode ?? "image";
    filter = v?.notes ?? "all";
    Signals.restoreRanges(v?.ranges);
    if (scene && v) {
      if (
        v.space &&
        [...$("lensSpace").options].some((x) => x.value === v.space)
      ) {
        $("lensSpace").value = v.space;
        setSpace();
      }
      yaw = v.yaw;
      pitch = v.pitch;
      zoom = v.zoom;
    }
    redrawProjections();
    graph();
    render();
  }
  function detach() {
    rememberRow();
    mounted = false;
    routeController.abort();
    routeController = new AbortController();
    Dock.unmount();
    leaveRecording();
    track = undefined;
    filter = "all";
    for (const open of document.querySelectorAll<HTMLDialogElement>(
      "dialog[open]",
    ))
      open.close();
    dialog.replaceChildren();
    stash.append($("error"), deck, board, toolbar, ...Object.values(panels));
    node("#noteTrack")?.replaceChildren();
    caption.textContent = "";
    panels.notes.replaceChildren();
    panels.streams.replaceChildren();
    panels.values.replaceChildren();
  }
  async function navigate() {
    if (writing || pendingSettings) {
      navigateAfterSave = true;
      return;
    }
    navigateAfterSave = false;
    const body = app.querySelector(".ws-body");
    if (body) {
      scrollPositions.set(routeKey, body.scrollTop);
      if (scrollPositions.size > 64)
        scrollPositions.delete(scrollPositions.keys().next().value!);
    }
    routeKey = location.hash;
    detach();
    app.inert = true;
    const { signal } = routeController;
    try {
      await start();
      if (signal.aborted) return;
      const current = app.querySelector(".ws-body");
      if (current) {
        const saved = scrollPositions.get(routeKey);
        current.scrollTop = saved ?? 0;
        if (saved === undefined)
          current
            .querySelector(".run-evidence[open]")
            ?.scrollIntoView({ block: "start" });
      }
    } catch (err) {
      if (signal.aborted || cancelled(err)) return;
      Live.loadError();
      app.inert = false;
      app.innerHTML = `<div class="ws-content"><a href="workspace#projects">${ui("Projects")}</a>　<a href="workspace#datasets">${ui("Datasets")}</a>　<a href="workspace#machines">${ui("Settings")} › ${ui("Machines")}</a><p>${html(remoteMachine)} ${html(err)}</p></div>`;
    }
  }
  Views.connect({
    api,
    go,
    fail,
    modal,
    assets,
    index: () => index,
    dialog,
    artifactTrail(asset, file) {
      const [label, parents] = projectPath(
        asset.project,
        "artifacts",
        asset.name + " · v" + asset.version,
      );
      parents.push([
        label,
        "project/" + asset.project + "/artifacts/" + asset.artifact,
      ]);
      node(".ws-path").innerHTML = trail(file, parents);
      node('.ws-side a[href="#datasets"]').classList.remove("chosen");
      node('.ws-side a[href="#projects"]').classList.add("chosen");
    },
  });
  initialize();
  window.addEventListener("hashchange", navigate);
  window.addEventListener("pagehide", rememberRow);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) rememberRow();
  });
  void navigate();
}
