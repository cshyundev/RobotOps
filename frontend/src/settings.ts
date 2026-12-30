// These requests are local to the controller, including when an SSH profile exists.
namespace LocalSettings {
  type Api = <T>(action: string, body?: unknown) => Promise<T>;
  const tr = (en: string, ko: string) => (isKorean ? ko : en);
  export const modelTitle = tr("Models", "모델");
  export const docsTitle = tr("Docs", "문서");

  interface Model {
    task: string;
    repo: string;
    tested: string;
    tested_terms: { license: string };
    terms?: { license: string };
    revision?: string;
    bytes?: number;
    error?: string;
  }
  interface Inventory {
    models: Model[];
    missing: string[];
  }
  interface Device {
    device: string;
    ram_available_gib: number;
    nvidia?: string[];
    nvidia_error?: string;
    torch_error?: string;
  }
  type Check = {
    valid: boolean;
    snapshot?: string;
    reason?: string;
    weights?: { cache_name_matched: boolean | null }[];
  };

  function action(label: string, fn: () => void, style = "") {
    const button = el("button", label, style);
    button.type = "button";
    button.onclick = fn;
    return button;
  }
  function disclosure(title: string) {
    const item = el("details");
    item.append(el("summary", title));
    return item;
  }
  function status() {
    const line = el("p", undefined, "settings-status");
    line.setAttribute("role", "status");
    return line;
  }

  export function models(
    root: HTMLElement,
    api: Api,
    bytes: (n: number) => string,
  ) {
    const header = el("div", undefined, "ws-row");
    const list = el("div");
    const note = status();
    const device = status();
    const packages = status();
    const checks = new Map<string, HTMLElement>();
    const fieldset = el("fieldset");
    fieldset.className = "settings-group";
    async function run(label: string, fn: () => Promise<string>) {
      if (fieldset.disabled) return;
      fieldset.disabled = true;
      note.textContent = label;
      note.classList.remove("failed");
      try {
        note.textContent = await fn();
      } catch (error) {
        note.classList.add("failed");
        note.textContent =
          error instanceof Error ? error.message : String(error);
      } finally {
        fieldset.disabled = false;
      }
    }

    function row(model: Model) {
      const names: Record<string, string> = {
        depth: tr("Depth estimation", "깊이 추정"),
        embedding: tr("Image embeddings", "이미지 임베딩"),
        siglip: tr("Image and text search", "이미지·텍스트 검색"),
      };
      const item = disclosure(names[model.task] ?? model.task);
      item.className = "model-row";
      item.dataset.model = model.task;
      const summary = item.querySelector("summary")!;
      const name = el("div");
      name.append(el("b", summary.textContent!), el("small", model.repo));
      const state = el(
        "span",
        model.bytes !== undefined
          ? tr("Available", "사용 가능") + " · " + bytes(model.bytes)
          : tr("Not available", "사용 불가"),
        model.bytes !== undefined ? "model-ready" : "",
      );
      summary.replaceChildren(name, state);
      const result = status();
      checks.set(model.task, result);
      name.append(result);
      const detail = el("div", undefined, "model-detail");
      if (model.error) detail.append(el("p", model.error));
      const input = el("input");
      input.value = model.revision ?? model.tested;
      input.spellcheck = false;
      input.maxLength = 40;
      input.autocomplete = "off";
      input.setAttribute("aria-label", tr("Model revision", "모델 리비전"));
      const line = el("div", undefined, "ws-row");
      const choices = el("div", undefined, "model-buttons");
      const confirm = el("div", undefined, "model-review");
      const info = el("p");
      const cache = action(tr("Use cached model", "캐시에서 적용"), () =>
        review(false),
      );
      const download = action(tr("Download and use", "다운로드 후 적용"), () =>
        review(true),
      );
      choices.append(cache, download);
      function change() {
        confirm.replaceChildren();
        choices.hidden = false;
        const known =
          input.value === model.tested
            ? model.tested_terms
            : input.value === model.revision
              ? model.terms
              : undefined;
        const valid = /^[a-f0-9]{40}$/.test(input.value);
        cache.disabled = download.disabled = !valid;
        info.textContent = !valid
          ? tr("Enter a full 40-character commit.", "40자리 커밋을 입력하세요.")
          : known
            ? known.license +
              " · " +
              (input.value === model.tested
                ? tr("Tested revision", "검증한 리비전")
                : tr("Current revision", "현재 리비전"))
            : tr(
                "Other revisions require prior license review on this machine.",
                "다른 리비전은 이 머신에서 사전에 라이선스를 검토해야 합니다.",
              );
      }
      function review(network: boolean) {
        const revision = input.value;
        choices.hidden = true;
        confirm.replaceChildren(
          el(
            "p",
            network
              ? tr(
                  "RobotOps may download over 1 GB from Hugging Face. Keep the app running.",
                  "Hugging Face에서 1GB 이상 받을 수 있습니다. 앱을 종료하지 마세요.",
                )
              : tr(
                  "Only local cache files will be read.",
                  "로컬 캐시만 확인합니다.",
                ),
          ),
          el(
            "p",
            tr(
              "Verify and set this revision as the local default?",
              "검증 후 이 리비전을 로컬 기본값으로 설정할까요?",
            ),
          ),
          el("code", model.repo + " @ " + revision),
        );
        const buttons = el("div", undefined, "model-buttons");
        buttons.append(
          action(ui("Cancel"), change),
          action(
            network
              ? tr("Confirm download", "다운로드 확인")
              : tr("Confirm activation", "적용 확인"),
            () => {
              if (input.value !== revision) return change();
              void run(
                network
                  ? tr("Installing model…", "모델 설치 중…")
                  : tr("Verifying local files…", "로컬 파일 검증 중…"),
                async () => {
                  await api("local/activate", {
                    task: model.task,
                    revision,
                    mode: network ? "download" : "cache",
                    confirm: true,
                  });
                  await refresh();
                  return (
                    model.repo +
                    " · " +
                    tr("Local default updated", "로컬 기본값 변경 완료")
                  );
                },
              );
            },
            "go",
          ),
        );
        confirm.append(buttons);
        buttons.querySelector("button")?.focus();
      }
      input.oninput = change;
      line.append(
        input,
        action(tr("Tested revision", "검증한 리비전"), () => {
          input.value = model.tested;
          change();
        }),
      );
      change();
      detail.append(line, info, choices, confirm);
      item.append(detail);
      return item;
    }

    async function refresh() {
      const inventory = await api<Inventory>("local/models");
      checks.clear();
      list.replaceChildren(...inventory.models.map(row));
      packages.textContent = inventory.missing.length
        ? tr("Missing inference packages · ", "추론 패키지 누락 · ") +
          inventory.missing.join(", ")
        : "";
      return "";
    }
    const load = () =>
      void run(tr("Checking local models…", "로컬 모델 확인 중…"), refresh);
    header.append(
      el("h1", tr("Vision models", "비전 모델")),
      action(
        tr("Check device", "장치 확인"),
        () =>
          void run(tr("Checking device…", "장치 확인 중…"), async () => {
            const hw = await api<Device>("local/hardware");
            device.textContent = [
              hw.device.toUpperCase(),
              ...(hw.nvidia ?? []),
              hw.ram_available_gib +
                tr(" GiB RAM available", " GiB RAM 사용 가능"),
              hw.torch_error,
              hw.nvidia_error,
            ]
              .filter(Boolean)
              .join(" · ");
            return "";
          }),
      ),
      action(
        tr("Verify weights", "가중치 검증"),
        () =>
          void run(tr("Checking SHA-256…", "SHA-256 확인 중…"), async () => {
            const results = await api<Record<string, Check>>("local/verify");
            for (const [key, test] of Object.entries(results)) {
              const msg = checks.get(key);
              if (!msg) continue;
              msg.classList.toggle("failed", !test.valid);
              msg.textContent = test.valid
                ? test.snapshot?.slice(0, 10) +
                  " · " +
                  (test.weights?.every((w) => w.cache_name_matched)
                    ? tr("SHA-256 matches cache", "캐시 SHA-256 일치")
                    : tr(
                        "SHA-256 computed without a reference",
                        "비교값 없이 SHA-256 계산 완료",
                      ))
                : test.reason || tr("Unavailable", "사용 불가");
            }
            return "";
          }),
      ),
      action(tr("Refresh", "새로고침"), load),
    );
    fieldset.append(
      header,
      el(
        "p",
        tr(
          "Local machine only. Optical flow, tracking and segmentation are built in.",
          "이 머신에만 적용됩니다. 광류, 추적, 분할은 기본 제공됩니다.",
        ),
      ),
      device,
      packages,
      list,
    );
    root.append(fieldset, note);
    load();
  }

  interface Command {
    name: string;
    group: string;
    description: string;
    help: string;
  }
  interface Tool {
    name: string;
    description: string;
    schema: unknown;
  }
  export async function docs(root: HTMLElement, api: Api) {
    const header = el("div", undefined, "ws-row");
    const search = el("input");
    search.type = "search";
    search.placeholder = tr("Search CLI and MCP", "CLI 및 MCP 검색");
    search.setAttribute("aria-label", search.placeholder);
    const note = status();
    note.textContent = tr("Loading reference…", "문서 불러오는 중…");
    const rows = el("div");
    const connection = disclosure(
      tr("MCP connection settings", "MCP 연결 설정"),
    );
    connection.className = "ws-box";
    connection.append(
      el(
        "p",
        tr(
          "Use this configuration in a trusted local client. Keep the workspace paths private. Start with workspace_query for read access.",
          "신뢰하는 로컬 클라이언트에서 사용하세요. 작업 경로는 외부에 공유하지 마세요. 조회에는 workspace_query를 사용합니다.",
        ),
      ),
    );
    const config = el("pre");
    connection.append(config);
    connection.ontoggle = async () => {
      if (!connection.open || config.textContent) return;
      try {
        config.textContent = JSON.stringify(
          await api("local/connection"),
          null,
          2,
        );
      } catch (err) {
        if (root.isConnected) note.textContent = String(err);
      }
    };
    const version = el("small");
    header.append(
      el("h1", tr("Command reference", "명령어 안내")),
      version,
      search,
    );
    root.append(header, connection, note, rows);
    const reference = await api<{ version: string; commands: Command[] }>(
      "local/docs",
    );
    version.textContent = "RobotOps " + reference.version;
    const groups = new Map<string, HTMLElement>();
    function add(group: string, title: string, desc: string, help: string) {
      let section = groups.get(group);
      if (!section) {
        section = el("section", undefined, "ws-box");
        section.append(el("h2", group));
        groups.set(group, section);
        rows.append(section);
      }
      const item = disclosure("");
      item.dataset.command = title;
      item
        .querySelector("summary")!
        .append(el("code", title), el("span", desc));
      item.append(el("pre", help));
      section.append(item);
    }
    function filter() {
      const q = search.value.toLocaleLowerCase().trim();
      let any = false;
      for (const [group, section] of groups) {
        let visible = false;
        for (const row of section.querySelectorAll("details")) {
          row.hidden = !(group + " " + row.textContent)
            .toLocaleLowerCase()
            .includes(q);
          visible ||= !row.hidden;
        }
        section.hidden = !visible;
        any ||= visible;
      }
      note.textContent = any
        ? ""
        : tr("No matching commands.", "일치하는 명령어가 없습니다.");
    }
    search.oninput = filter;
    for (const c of reference.commands)
      add(c.group, c.name, c.description, c.help);
    filter();
    try {
      const tools = await api<Tool[]>("local/mcp");
      for (const t of tools)
        add(
          "MCP",
          t.name,
          t.description.split(". ")[0],
          t.description + "\n\n" + JSON.stringify(t.schema, null, 2),
        );
      filter();
    } catch (err) {
      if (root.isConnected) note.textContent = String(err);
    }
  }
}
