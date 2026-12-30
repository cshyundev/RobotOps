// ViewSpec is the transport boundary. The existing player owns the clock,
// rendering and panel interactions for both recordings and composed views.
namespace Views {
  type Recording = { kind: "episode"; release: string; episode: string };
  type FileRef = {
    kind: "artifact";
    artifact: string;
    file: string;
    mode?: "auto" | "panel";
  };
  type Report = { kind: "report"; project: string; report: string };
  type Source = Recording | FileRef | Report;
  type Binding = {
    source: Source;
    alias: string;
    time?: "timestamp" | "elapsed" | null;
    world?: boolean;
    offset_s?: number;
    tolerance_s?: number;
  };
  export type Spec = {
    sources: Binding[];
    tree?: Dock.Tree | null;
    charts?: Signals.Settings;
    camera?: string | null;
  };
  export interface Info {
    spec: Spec;
    title: string | null;
    reference: string | null;
    panels: Record<string, string>;
    available: Dock.Panel[];
    matched: Record<string, { samples: number; gaps: number }>;
  }
  interface Summary {
    view: string;
    title: string;
    revision: number;
  }
  interface Catalog {
    release: {
      title: string;
      release: string;
      episodes: Record<string, { title: string }>;
    }[];
    report: { title: string; project: string; report: string }[];
  }
  interface Asset {
    artifact: string;
    project: string;
    name: string;
    version: number;
    run: string | null;
  }
  type Api = <T>(action: string, body?: unknown) => Promise<T>;
  type Actions = {
    api: Api;
    go: (path: string) => void;
    fail: (e: unknown) => void;
    modal: (
      title: string,
      content: string,
      submit?: () => unknown,
      action?: string,
    ) => void;
    assets: () => Promise<Asset[]>;
    index: () => Catalog;
    dialog: HTMLDialogElement;
  };
  const tr = (en: string, ko: string) => (isKorean ? ko : en);
  export const label = tr("Views", "저장한 뷰");
  let ctx: Actions;
  export function connect(actions: Actions) {
    ctx = actions;
  }
  function input(label: string, value: string, id?: string) {
    const field = el("label", label),
      control = el("input");
    if (id) control.id = id;
    control.value = value;
    field.append(control);
    return { field, control };
  }
  function pick(label: string, values: [string, string][], value = "") {
    const field = el("label", label),
      control = el("select");
    for (const [key, text] of values)
      control.add(new Option(text, key, false, key === value));
    field.append(control);
    return { field, control };
  }
  const target = (s: Source) =>
    s.kind === "artifact"
      ? "artifact/" + s.artifact
      : s.kind === "report"
        ? "project/" + s.project + "/reports/" + s.report
        : "data/" + s.release + "/" + s.episode;
  const describe = (s: Source) =>
    s.kind === "artifact"
      ? s.file
      : s.kind === "report"
        ? s.project + " / " + s.report
        : s.release + " / " + s.episode;
  export async function library() {
    const { api, dialog } = ctx;
    ctx.modal(label, '<div id="savedViews"></div>');
    const root = dialog.querySelector<HTMLElement>("#savedViews")!;
    const create = el("button", tr("＋ New view", "＋ 새 뷰"), "go");
    create.id = "newView";
    create.onclick = () => void edit([]).catch(ctx.fail);
    root.append(create);
    let offset = 0;
    async function load() {
      const list = await api<{ items: Summary[]; total: number }>("view-list", {
        offset,
      });
      if (!list.total)
        root.append(
          el(
            "p",
            tr(
              "Combine recordings, artifacts and reports from this machine.",
              "이 머신의 녹화, 아티팩트, 리포트를 연결하세요.",
            ),
          ),
        );
      for (const item of list.items) {
        const a = el("a", item.title, "ws-item view-link");
        a.href = "#viewer/" + item.view + "/" + item.revision;
        a.append(el("small", "v" + item.revision));
        a.onclick = () => dialog.close();
        root.append(a);
      }
      offset += list.items.length;
      if (offset < list.total) {
        const more = el("button", tr("More", "더 보기"));
        more.onclick = () => {
          more.remove();
          void load().catch(ctx.fail);
        };
        root.append(more);
      }
    }
    await load();
  }
  export async function prepare(spec: Spec) {
    await ctx.api("view-check", spec);
    const next = await ctx.api<{ id: string }>("view-preview", spec);
    return "#viewer/" + next.id.split(":")[1] + "/0";
  }
  export async function preview(spec: Spec) {
    const next = await ctx.api<{ id: string }>("view-preview", spec);
    const [, id] = next.id.split(":");
    ctx.dialog.close();
    ctx.go("viewer/" + id + "/0");
  }
  export async function artifact(artifact: string, file: string) {
    const source: FileRef = { kind: "artifact", artifact, file };
    const spec = { sources: [{ alias: "output", source }] };
    try {
      await ctx.api("view-check", spec);
    } catch (error) {
      if (!/\.(csv|tsv|tum)$/i.test(file)) throw error;
      source.mode = "panel";
      await ctx.api("view-check", spec);
    }
    return preview(spec);
  }
  export function report(project: string, report: string) {
    return preview({
      sources: [
        { alias: "report", source: { kind: "report", project, report } },
      ],
    });
  }
  export function recording(release: string, episode: string): Binding {
    return { alias: "input", source: { kind: "episode", release, episode } };
  }
  export async function edit(
    initial: Binding[],
    run?: { project: string; run: string },
    prior?: Spec,
  ) {
    const { api, dialog } = ctx,
      list = await ctx.assets(),
      index = ctx.index();
    const bindings = structuredClone(initial);
    ctx.modal(
      tr("View sources", "뷰 소스"),
      '<div id="viewSources"></div>',
      async () => {
        if (!bindings.length)
          throw Error(tr("Add a source.", "소스를 추가하세요."));
        const spec: Spec = { sources: bindings };
        const checked = await api<
          Info & { signals: Record<string, number>; cameras: string[] }
        >("view-check", spec);
        if (prior) {
          if (
            prior.camera === "*" ||
            (prior.camera && checked.cameras.includes(prior.camera))
          )
            spec.camera = prior.camera;
          // Do not silently bind old traces to different inputs occupying the same slot.
          const unchanged = initial.every(
            (b, k) =>
              b.alias === bindings[k]?.alias &&
              JSON.stringify(b.source) === JSON.stringify(bindings[k]?.source),
          );
          if (unchanged) {
            if (prior.charts)
              spec.charts = Object.fromEntries(
                Object.entries(prior.charts).filter(([, c]) =>
                  c.series.every((t) => t.axis < checked.signals[t.signal]),
                ),
              );
            if (
              initial.length === bindings.length &&
              prior.tree &&
              Dock.leaves(prior.tree).every((k) =>
                checked.available.includes(k),
              )
            )
              spec.tree = prior.tree;
          }
        }
        await preview(spec);
      },
      tr("Open viewer", "뷰어 열기"),
    );
    const root = dialog.querySelector<HTMLElement>("#viewSources")!;
    const cards = el("div");
    const choices: { name: string; value: Source | Asset }[] = [];
    for (const r of index.release)
      for (const [episode, info] of Object.entries(r.episodes))
        choices.push({
          name: r.release + " · " + info.title,
          value: { kind: "episode", release: r.release, episode },
        });
    for (const a of list)
      choices.push({
        name: [a.project, a.run, a.name, "v" + a.version]
          .filter(Boolean)
          .join(" · "),
        value: a,
      });
    for (const r of index.report)
      choices.push({
        name: r.project + " · " + r.title,
        value: { kind: "report", report: r.report, project: r.project },
      });
    const group = pick(
      tr("Add source", "소스 추가"),
      [
        ["artifact", tr("Artifact", "아티팩트")],
        ["episode", ui("Episode")],
        ["report", tr("Report", "리포트")],
      ],
      list.length ? "artifact" : "episode",
    );
    group.control.id = "viewKind";
    const item = pick(tr("Source", "소스"), []),
      file = pick(tr("File", "파일"), []);
    item.control.id = "viewItem";
    file.control.id = "viewFile";
    const add = el("button", tr("＋ Add", "＋ 추가"));
    add.id = "addSource";
    const fields = el("div", undefined, "view-fields");
    fields.append(group.field, item.field);
    const picker = el("div");
    picker.append(fields, file.field, add);
    root.append(cards, picker);
    let request = 0;
    async function files() {
      const seq = ++request;
      file.control.replaceChildren();
      file.field.hidden = true;
      add.disabled = true;
      if (!item.control.value) return;
      const v = choices[Number(item.control.value)].value;
      if (!("kind" in v)) {
        const data = await api<{ manifest: Record<string, { size: number }> }>(
          "artifact/inspect",
          { artifact: v.artifact },
        );
        if (seq !== request) return;
        for (const [key, entry] of Object.entries(data.manifest)) {
          const option = new Option(key, key);
          option.disabled =
            entry.size > 32 * 1024 ** 2 ||
            !/\.(csv|tsv|ply|tum|txt|log|md|jsonl?|ya?ml|html?|png|jpe?g|webp|gif|webm|mp4)$/i.test(
              key,
            );
          file.control.add(option);
        }
        file.field.hidden = false;
        file.control.selectedIndex = [...file.control.options].findIndex(
          (o) => !o.disabled,
        );
        if (file.control.selectedIndex < 0) return;
      }
      add.disabled = false;
    }
    function update() {
      item.control.replaceChildren();
      choices.forEach(({ name, value }, i) => {
        if (
          ("kind" in value ? value.kind : "artifact") === group.control.value
        ) {
          const selected =
            run &&
            !("kind" in value) &&
            run.run === value.run &&
            run.project === value.project;
          item.control.add(new Option(name, String(i), false, selected));
        }
      });
      if (!item.control.options.length)
        item.control.add(new Option(tr("No sources", "소스 없음"), ""));
      void files().catch(ctx.fail);
    }
    group.control.onchange = update;
    item.control.onchange = () => void files().catch(ctx.fail);
    function draw() {
      cards.replaceChildren();
      const timed = (s: Source) =>
        s.kind === "episode" ||
        (s.kind === "artifact" &&
          s.mode !== "panel" &&
          /\.(tum|tsv|csv)$/i.test(s.file));
      const spatial = (s: Source) =>
        s.kind === "episode" ||
        (s.kind === "artifact" &&
          s.mode !== "panel" &&
          /\.(ply|tum)$/i.test(s.file));
      const primary =
        bindings.find((b) => b.source.kind === "episode") ??
        bindings.find((b) => timed(b.source)) ??
        bindings.find((b) => spatial(b.source));
      for (const b of bindings) {
        const s = b.source;
        const card = el("section", undefined, "view-binding"),
          row = el("div", undefined, "ws-row"),
          link = el("a", describe(s), "view-link");
        link.href = "#" + target(s);
        const remove = el("button", "×");
        remove.ariaLabel = tr("Remove source", "소스 제거");
        remove.onclick = () => {
          bindings.splice(bindings.indexOf(b), 1);
          draw();
        };
        row.append(link, el("span", undefined, "space"), remove);
        card.append(row);
        const alias = input(tr("Alias", "이름"), b.alias);
        alias.control.oninput = () => (b.alias = alias.control.value);
        const fields = el("div", undefined, "view-fields");
        fields.append(alias.field);
        card.append(fields);
        if (b === primary) {
          b.offset_s = 0;
          b.time = null;
          fields.append(
            el(
              "small",
              tr("Reference · native clock", "기준 소스 · 원래 시간축"),
            ),
          );
        } else if (timed(s)) {
          const time = pick(
            tr("Clock", "시간축"),
            [
              ["", tr("Choose alignment", "정렬 방식 선택")],
              ["timestamp", tr("Same timestamps", "동일 타임스탬프")],
              ["elapsed", tr("Align starts", "시작점 기준")],
            ],
            b.time || "",
          );
          time.control.onchange = () => {
            b.time = (time.control.value as Binding["time"]) || null;
            draw();
          };
          fields.append(time.field);
          if (b.time) {
            for (const [key, title, def] of [
              ["offset_s", tr("Offset (s)", "오프셋 (초)"), 0],
              ["tolerance_s", tr("Tolerance (s)", "허용 오차 (초)"), 0.05],
            ] as const) {
              const setting = input(title, String(b[key] ?? def));
              setting.control.type = "number";
              setting.control.step = "any";
              setting.control.oninput = () =>
                (b[key] = setting.control.valueAsNumber);
              fields.append(setting.field);
            }
          }
        }
        if (primary !== b && spatial(s)) {
          const label = el(
            "label",
            tr(
              "Overlay 3D · same frame and scale",
              "3D 겹치기 · 좌표계와 스케일 일치",
            ),
            "inline",
          );
          const check = el("input");
          check.type = "checkbox";
          check.checked = !!b.world;
          check.onchange = () => (b.world = check.checked);
          label.prepend(check);
          card.append(label);
        }
        if (s.kind === "artifact" && /\.(csv|tsv|tum)$/i.test(s.file)) {
          const button = el(
            "button",
            s.mode === "panel"
              ? tr("Use numeric data", "숫자 데이터로 사용")
              : tr("Show as text", "텍스트로 보기"),
          );
          button.onclick = () => {
            s.mode = s.mode === "panel" ? "auto" : "panel";
            draw();
          };
          card.append(button);
        }
        cards.append(card);
      }
      picker.hidden = bindings.length >= 8;
    }
    add.onclick = () => {
      const v = choices[Number(item.control.value)].value;
      const source: Source =
        "kind" in v
          ? v
          : {
              kind: "artifact",
              artifact: v.artifact,
              file: file.control.value,
            };
      let num = bindings.length + 1;
      while (bindings.some((b) => b.alias === "source" + num)) num++;
      bindings.push({ alias: "source" + num, source });
      draw();
    };
    draw();
    update();
  }
  function initial(info: Info, ep: Episode): Dock.Tree {
    const pieces: Dock.Panel[] = [];
    if (ep.cameras.length) pieces.push("image");
    if (
      ep.cloud ||
      ep.robot ||
      ep.calibration.items.length ||
      Object.keys(ep.paths).length ||
      ep.streams?.some(Streams.spatial)
    )
      pieces.push("scene");
    if (Object.keys(ep.signals).length) pieces.push("signal");
    pieces.push(...(Object.keys(info.panels) as Dock.Panel[]));
    if (!pieces.length) return ep.streams?.length ? "streams" : "values";
    function grid(values: Dock.Panel[], axis: "x" | "y"): Dock.Tree {
      if (values.length === 1) return values[0];
      const mid = Math.ceil(values.length / 2),
        other = axis === "x" ? "y" : "x";
      return Dock.split(
        grid(values.slice(0, mid), other),
        grid(values.slice(mid), other),
        axis,
        mid / values.length,
      );
    }
    if (pieces.length === 3)
      return Dock.split(Dock.split(pieces[0], pieces[1]), pieces[2], "y", 0.64);
    return grid(pieces, "x");
  }
  async function content(panel: HTMLElement, b: Binding) {
    const s = b.source;
    if (s.kind === "report") {
      const frame = el("iframe");
      frame.title = b.alias;
      frame.setAttribute("sandbox", "allow-scripts");
      frame.src = ownerPath(
        "workspace-report?project=" +
          encodeURIComponent(s.project) +
          "&report=" +
          encodeURIComponent(s.report),
      );
      panel.append(frame);
    } else if (s.kind === "artifact") {
      const result = await ctx.api<{
        kind: string;
        src?: string;
        text?: string;
        truncated?: boolean;
      }>("artifact/preview", { artifact: s.artifact, file: s.file });
      if (result.kind === "image" || result.kind === "video") {
        const media = el(result.kind === "image" ? "img" : "video");
        if (media instanceof HTMLVideoElement) media.controls = true;
        media.src = result.src || "";
        panel.append(media);
      } else
        panel.append(
          el("pre", (result.text || "") + (result.truncated ? "\n…" : "")),
        );
    }
  }
  export async function mount(
    key: string,
    version: string,
    signal: AbortSignal,
    surface: ReturnType<typeof Dock.surface>,
  ) {
    const { api, dialog } = ctx;
    const { tools, panels, board, stash } = surface;
    const id = "vs:" + key + ":" + version;
    await choose(id, 0, null, null, signal);
    signal.throwIfAborted();
    if (!e) throw Error($("error").textContent || "Could not open view");
    const episode = current();
    const info = episode.view_info;
    if (episode.id !== id || !info)
      throw Error($("error").textContent || "Missing view");
    $("region").hidden = true;
    const spec = info.spec;
    const title = document.querySelector<HTMLElement>(".ws-path strong")!;
    title.textContent = title.title = info.title || tr("Draft", "임시 뷰");
    const libraryLink = el("button", label);
    libraryLink.onclick = () => void library().catch(ctx.fail);
    const separator = el("span", "›");
    separator.setAttribute("aria-hidden", "true");
    title.before(libraryLink, separator);
    let tree = spec.tree || initial(info, episode);
    const cards: Partial<Record<Dock.Panel, HTMLElement>> = { ...panels };
    const labels: Partial<Record<Dock.Panel, string>> = { ...Dock.names };
    for (const [index, b] of spec.sources.entries()) {
      const slot = ("file" + (index + 1)) as Dock.Panel;
      if (!info.panels[slot]) continue;
      const panel = el("section", undefined, "panel view-content");
      labels[slot] = b.alias + " · " + describe(b.source);
      cards[slot] = panel;
      void content(panel, b).catch((err) => {
        if (!signal.aborted) panel.textContent = String(err);
      });
      signal.addEventListener(
        "abort",
        () => {
          panel.replaceChildren();
          panel.remove();
        },
        { once: true },
      );
    }
    const recording = spec.sources.find(
      (b) => b.source.kind === "episode",
    )?.source;
    const track =
      recording?.kind === "episode"
        ? Streams.inspector(
            panels.streams,
            episode.streams || [],
            n,
            (s, row, reference) =>
              api("primitive", {
                release: recording.release,
                episode: recording.episode,
                name: s.name,
                row,
                reference,
                limit: 4096,
              }),
          )
        : undefined;
    function follow() {
      if (!stash.contains(panels.streams)) track?.update(i);
      if (!stash.contains(panels.values)) {
        panels.values.replaceChildren(
          ...Object.keys(episode.signals).map((k) => {
            const row = el("div");
            row.append(
              el("small", k),
              document.createTextNode(rowText(k, i, 6)),
            );
            return row;
          }),
        );
      }
    }
    document.addEventListener("workspace-row", follow, { signal });
    const sources = el(
      "button",
      tr("Sources", "소스") + " · " + spec.sources.length,
    );
    sources.id = "viewBindings";
    function snapshot(): Spec {
      return {
        ...spec,
        tree,
        charts: Signals.settings(),
        camera: $("camera").value || null,
      };
    }
    sources.onclick = () =>
      void edit(spec.sources, undefined, snapshot()).catch(ctx.fail);
    const save = el("button", tr("Save view", "뷰 저장"), "go");
    save.id = "saveView";
    const picker = el("button", label);
    picker.onclick = () => void library().catch(ctx.fail);
    const status = el(
      "small",
      info.reference ? tr("Clock · ", "시간축 · ") + info.reference : "",
    );
    for (const [alias, m] of Object.entries(info.matched)) {
      status.append(
        document.createTextNode(
          "　" + alias + " · " + m.samples + "/" + (m.samples + m.gaps),
        ),
      );
    }
    tools.append(sources, status, el("span", undefined, "space"), picker, save);
    save.onclick = () => {
      ctx.modal(
        tr("Save view", "뷰 저장"),
        '<div id="viewName"></div>',
        async () => {
          const view = ident.control.value.trim();
          const doc = await api<Summary>("view-save", {
            view,
            title: name.control.value.trim(),
            previous: view === key ? Number(version) : 0,
            spec: snapshot(),
          });
          dialog.close();
          ctx.go("viewer/" + doc.view + "/" + doc.revision);
        },
      );
      const ident = input(
        "ID",
        info.title ? key : "view-" + crypto.randomUUID().slice(0, 8),
        "viewId",
      );
      const name = input(ui("Name"), info.title || "", "viewTitle");
      dialog.querySelector("#viewName")!.append(name.field, ident.field);
      name.control.focus();
    };
    function update(next: Dock.Tree) {
      tree = next;
      spec.tree = tree;
      Dock.mount(board, tree, cards, stash, update, follow, labels);
    }
    Dock.panelButton(tools, () => tree, info.available, update, labels);
    if (spec.camera && $("camera").value !== spec.camera) {
      $("camera").value = spec.camera;
      cameras();
      if (scene && lenses.length) lensOptions();
      requestPhotos(i);
    }
    Signals.restore(spec.charts || {});
    update(tree);
    Live.attach({ tree: () => tree, update, available: info.available });
    graph();
    render();
  }
}
