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
    artifactTrail: (asset: Asset, file: string) => void;
  };
  const tr = (en: string, ko: string) => (isKorean ? ko : en);
  export const label = tr("Saved views", "저장한 뷰");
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
        : s.release +
          " / " +
          (ctx.index().release.find((r) => r.release === s.release)?.episodes[
            s.episode
          ]?.title ?? s.episode);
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
              "Compare recordings and artifacts from this machine.",
              "이 머신의 녹화와 아티팩트를 비교하세요.",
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
  export function supported(file: string, size: number) {
    return (
      size > 0 &&
      size <= 32 * 1024 ** 2 &&
      /\.(csv|tsv|ply|tum|txt|log|md|jsonl?|ya?ml|png|jpe?g|webp|gif|webm|mp4)$/i.test(
        file,
      )
    );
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
  export function recording(release: string, episode: string): Binding {
    return { alias: "input", source: { kind: "episode", release, episode } };
  }
  export async function edit(initial: Binding[], prior?: Spec) {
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
    const group = pick(
      tr("Add source", "소스 추가"),
      [
        ["artifact", tr("Artifact", "아티팩트")],
        ["episode", ui("Episode")],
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
          option.disabled = !supported(key, entry.size);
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
          item.control.add(new Option(name, String(i)));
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
  // Only format small, complete, unquoted tables. Keep ambiguous or
  // truncated content verbatim, including every field and its precision.
  export function textPreview(file: string, text = "", truncated = false) {
    const raw = () =>
      el(
        "pre",
        (text || tr("Empty file", "빈 파일")) + (truncated ? "\n…" : ""),
      );
    if (truncated || !/\.[ct]sv$/i.test(file) || text.includes('"'))
      return raw();
    const lines = text.replace(/\r?\n$/, "").split(/\r?\n/);
    if (lines.length < 2 || lines.length > 500) return raw();
    const sep = /\.tsv$/i.test(file) ? "\t" : ",";
    const rows = lines.map((line) => line.split(sep));
    const width = rows[0].length;
    if (width < 2 || width > 32 || rows.some((row) => row.length !== width))
      return raw();
    const table = el("table", undefined, "result-table");
    const header = rows[0].some((cell) => !Number.isFinite(Number(cell)));
    for (const [index, row] of rows.entries()) {
      const line = table.insertRow();
      for (const cell of row)
        line.append(el(header && !index ? "th" : "td", cell));
    }
    return table;
  }
  async function content(panel: HTMLElement, b: Binding) {
    const s = b.source;
    if (s.kind === "artifact") {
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
      } else panel.append(textPreview(s.file, result.text, result.truncated));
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
    // Keep v1 pins and original fileN indices intact. Reports are read only
    // on the project report page, including when following old bookmarks.
    const inputs = spec.sources.filter((b) => b.source.kind !== "report");
    if (!inputs.length) {
      const first = spec.sources[0].source;
      if (first.kind === "report") {
        location.replace(
          "#" +
            (spec.sources.length === 1
              ? target(first)
              : "project/" + first.project + "/reports"),
        );
        return;
      }
    }
    const title = document.querySelector<HTMLElement>(".ws-path strong")!;
    const only = inputs.length === 1 ? inputs[0].source : undefined;
    if (!info.title && only?.kind === "artifact") {
      const asset = await api<Asset>("artifact/inspect", {
        artifact: only.artifact,
      });
      signal.throwIfAborted();
      ctx.artifactTrail(asset, only.file);
    } else {
      title.textContent = title.title = info.title || tr("Draft", "임시 뷰");
      const libraryLink = el("button", label);
      libraryLink.onclick = () => void library().catch(ctx.fail);
      const separator = el("span", "›");
      separator.setAttribute("aria-hidden", "true");
      title.before(libraryLink, separator);
    }
    // A file-only view has a synthetic one-row clock, not recording checks.
    const available = Dock.available(episode).filter(
      (p) => info.reference !== null && info.available.includes(p),
    );
    const cards: Partial<Record<Dock.Panel, HTMLElement>> = { ...panels };
    const labels: Partial<Record<Dock.Panel, string>> = { ...Dock.names };
    for (const [index, b] of spec.sources.entries()) {
      const slot = ("file" + (index + 1)) as Dock.Panel;
      if (!info.panels[slot] || b.source.kind !== "artifact") continue;
      available.push(slot);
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
    let tree =
      Dock.visibleTree(spec.tree, available) ?? Dock.autoLayout(available);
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
    const sources = el("button", tr("Sources", "소스") + " · " + inputs.length);
    sources.id = "viewBindings";
    function snapshot(): Spec {
      // Old mixed views can have report slots before the files we keep.
      function reindex(t: Dock.Tree): Dock.Tree {
        if (typeof t !== "string")
          return { ...t, first: reindex(t.first), second: reindex(t.second) };
        if (!t.startsWith("file")) return t;
        const binding = spec.sources[Number(t.slice(4)) - 1];
        return ("file" + (inputs.indexOf(binding) + 1)) as Dock.FilePanel;
      }
      return {
        ...spec,
        sources: inputs,
        tree: inputs.length === spec.sources.length ? tree : reindex(tree),
        charts: Signals.settings(),
        camera: $("camera").value || null,
      };
    }
    sources.onclick = () => void edit(inputs, snapshot()).catch(ctx.fail);
    const save = el("button", tr("Save view", "뷰 저장"), "go");
    save.id = "saveView";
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
    tools.append(sources, status, el("span", undefined, "space"));
    tools.append(save);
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
      tools.querySelector("#addPanel")?.remove();
      Dock.panelButton(tools, () => tree, available, update, labels);
    }
    if (spec.camera && $("camera").value !== spec.camera) {
      $("camera").value = spec.camera;
      cameras();
      if (scene && lenses.length) lensOptions();
      requestPhotos(i);
    }
    Signals.restore(spec.charts || {});
    update(tree);
    Live.attach({ tree: () => tree, update, available });
    graph();
    render();
  }
}
