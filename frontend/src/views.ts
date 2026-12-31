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
    images?: Images.Bindings;
    styles?: Components.Style[];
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
    dialog: HTMLDialogElement;
    artifactTrail: (asset: Asset, file: string) => void;
  };
  const tr = (en: string, ko: string) => (isKorean ? ko : en);
  let ctx: Actions;
  export function connect(actions: Actions) {
    ctx = actions;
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
    const { api } = ctx;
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
              ? "project/" + first.project + "/reports/" + first.report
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
      labels[slot] = b.alias + " · " + b.source.file;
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
    if (status.textContent) tools.append(status);
    const storage =
      "robotops.board:" + JSON.stringify([remoteMachine, id, episode.revision]);
    try {
      const saved = JSON.parse(sessionStorage.getItem(storage) ?? "null");
      if (Dock.valid(saved, available)) tree = saved;
    } catch {
      /* tab only */
    }
    function update(next: Dock.Tree, loading = false) {
      tree = next;
      Dock.mount(board, tree, cards, stash, update, follow, labels);
      if (!loading && !Live.temporary()) {
        try {
          sessionStorage.setItem(storage, JSON.stringify(tree));
        } catch {
          /* tab only */
        }
      }
    }
    if (spec.camera && $("camera").value !== spec.camera) {
      $("camera").value = spec.camera;
      cameras();
      if (scene && lenses.length) lensOptions();
      requestPhotos(i);
    }
    Signals.fromTab(spec.charts || {});
    update(tree, true);
    Live.attach({ tree: () => tree, update, available });
    graph();
    render();
  }
}
