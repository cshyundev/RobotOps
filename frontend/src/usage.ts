// Keep provider counters and RobotOps tool payloads on independent scales.
namespace AIUsage {
  const tr = (en: string, ko: string) => (isKorean ? ko : en);
  export const title = tr("AI usage", "AI 사용량");
  interface Stats {
    bucket?: string;
    events: number;
    response_tokens?: number;
    repeated_responses?: number;
    failures?: number;
    input_tokens?: number;
    output_tokens?: number;
    model_tokens?: number;
    cache_read?: number;
    cache_write?: number;
    reasoning?: number;
  }
  interface Summary {
    tracking: { enabled: boolean; encoding: string };
    totals: Stats;
    items: Stats[];
    more: boolean;
  }
  interface Entry extends Stats {
    id: number;
    time: string;
    transport: string;
    client: string;
    operation: string;
    provider: string;
    model: string;
    machine: string;
    version: string;
    status: string;
    elapsed_ms?: number;
    error?: string;
    encoding?: string;
    response_bytes?: number;
    project?: string;
    release?: string;
    session?: string;
    request_tokens?: number;
  }
  interface History {
    items: Entry[];
    before: number | null;
  }
  const number = (v?: number) => (v == null ? "—" : v.toLocaleString());
  const select = (
    name: string,
    options: Record<string, string>,
    value: string,
  ) => {
    const box = el("select");
    box.setAttribute("aria-label", name);
    for (const [v, t] of Object.entries(options)) box.add(new Option(t, v));
    box.value = value;
    return box;
  };
  export function attach(
    root: HTMLElement,
    signal: AbortSignal,
    api: <T>(action: string, body: unknown) => Promise<T>,
  ) {
    const controls = el("div", undefined, "ws-row usage-controls");
    const kind = select(
      tr("Record type", "기록 종류"),
      {
        tool: tr("Tool calls", "도구 호출"),
        model: tr("Model usage", "모델 사용량"),
      },
      "tool",
    );
    const days = select(
      tr("Period", "기간"),
      {
        1: tr("Last 24 hours", "최근 24시간"),
        7: tr("Last 7 days", "최근 7일"),
        30: tr("Last 30 days", "최근 30일"),
        0: tr("All time", "전체 기간"),
      },
      "7",
    );
    const group = select(
      tr("Group by", "분류"),
      {
        operation: tr("Operation", "기능"),
        provider_model: tr("Provider / model", "제공자 / 모델"),
        provider: tr("Provider", "제공자"),
        model: tr("Model", "모델"),
        client: tr("Client", "클라이언트"),
        transport: tr("Source", "출처"),
        machine: tr("Machine", "머신"),
        project: tr("Project", "프로젝트"),
        release: tr("Release", "릴리스"),
        day: tr("Day (UTC)", "날짜 (UTC)"),
        encoding: tr("Encoding", "토큰 산정 방식"),
        version: tr("Version", "버전"),
      },
      "operation",
    );
    const refresh = el("button", tr("Refresh", "새로고침"));
    const badge = el("span", undefined, "ws-chip");
    controls.append(
      el("h1", title),
      badge,
      el("span", undefined, "space"),
      kind,
      days,
      group,
      refresh,
    );
    const note = el("p"),
      stats = el("div", undefined, "usage-stats"),
      breakdown = el("section", undefined, "ws-box usage-breakdown");
    const history = el("section", undefined, "ws-box usage-history"),
      more = el("button", tr("Load older records", "이전 기록 보기")),
      status = el("p");
    status.setAttribute("role", "status");
    root.append(
      controls,
      note,
      stats,
      breakdown,
      el("h2", tr("Recorded events", "이벤트 기록")),
      history,
      more,
      status,
    );
    let revision = 0,
      before: number | null = null;
    const filter = () => ({
      kind: kind.value,
      ...(Number(days.value) ? { days: Number(days.value) } : {}),
    });
    const metric = (label: string, n?: number) => {
      const card = el("div", undefined, "ws-box");
      card.append(el("small", label), el("strong", number(n)));
      return card;
    };
    function draw(summary: Summary, model: boolean) {
      const t = summary.totals;
      badge.textContent = summary.tracking.enabled
        ? tr("Tracking on", "기록 중")
        : tr("Tracking off", "기록 중지");
      note.textContent = model
        ? tr(
            "Imported model events. Input includes cached tokens. Output includes reasoning. A dash means no reported value.",
            "가져온 모델 사용량입니다. 입력에 캐시가, 출력에 추론이 포함됩니다. — 는 미보고 값입니다.",
          )
        : tr(
            "CLI and MCP responses, including unattributed calls. Payload estimates are separate from provider usage.",
            "출처 미상의 호출을 포함한 CLI·MCP 응답입니다. 응답 추정치는 제공자 사용량과 별도로 집계됩니다.",
          );
      stats.replaceChildren(
        metric(
          model ? tr("Model events", "모델 이벤트") : tr("Calls", "호출"),
          t.events,
        ),
        ...(model
          ? [
              metric(tr("Input tokens", "입력 토큰"), t.input_tokens),
              metric(tr("Output tokens", "출력 토큰"), t.output_tokens),
              metric(tr("Total tokens", "합계 토큰"), t.model_tokens),
            ]
          : [
              metric(
                tr("Response tokens (est.)", "응답 토큰 추정치"),
                t.response_tokens,
              ),
              metric(
                tr("Repeated responses", "동일 응답 반복"),
                t.repeated_responses ?? 0,
              ),
              metric(tr("Failed calls", "실패한 호출"), t.failures ?? 0),
            ]),
      );
      const field = model ? "model_tokens" : "response_tokens";
      const max = Math.max(1, ...summary.items.map((x) => x[field] ?? 0));
      breakdown.replaceChildren(
        el(
          "h2",
          (model
            ? tr("Total tokens", "합계 토큰")
            : tr("Response tokens (est.)", "응답 토큰 추정치")) +
            " · " +
            group.selectedOptions[0].text,
        ),
      );
      for (const row of summary.items) {
        const line = el("div", undefined, "usage-bar"),
          bar = el("progress");
        bar.max = max;
        bar.value = row[field] ?? 0;
        const name = row.bucket ?? tr("Unassigned", "미지정");
        bar.setAttribute("aria-label", name);
        line.append(
          el("span", name),
          bar,
          el("small", number(row.events) + " ×"),
          el("b", number(row[field])),
        );
        breakdown.append(line);
      }
      if (summary.more)
        breakdown.append(
          el(
            "small",
            tr(
              "Showing 12 groups. Use the CLI for a longer list.",
              "12개 그룹을 표시합니다. CLI에서 더 조회할 수 있습니다.",
            ),
          ),
        );
      if (!t.events)
        breakdown.append(
          el(
            "p",
            model
              ? tr(
                  "No provider events. Import a usage file with robotctl usage import.",
                  "제공자 기록이 없습니다. robotctl usage import로 가져올 수 있습니다.",
                )
              : tr(
                  "No calls in this period.",
                  "이 기간에 호출 기록이 없습니다.",
                ),
          ),
        );
    }
    function append(page: History, model: boolean) {
      for (const r of page.items) {
        const row = el("details"),
          head = el("summary");
        const subject = model ? r.provider + " / " + r.model : r.operation;
        head.append(
          el("b", subject),
          el("span", r.client + " · " + r.transport),
          el("time", new Date(r.time).toLocaleString()),
          el(
            "strong",
            r.status === "error"
              ? r.error || r.status
              : number(
                  model
                    ? r.input_tokens! + r.output_tokens!
                    : r.response_tokens,
                ),
          ),
        );
        const detail = el(
          "small",
          [
            r.machine,
            r.project,
            r.release,
            "v" + r.version,
            r.session && "session " + r.session,
          ]
            .filter(Boolean)
            .join(" · "),
        );
        const extra = model
          ? [
              tr("Cache read", "캐시 읽기") + " " + number(r.cache_read),
              tr("Cache write", "캐시 쓰기") + " " + number(r.cache_write),
              tr("Reasoning", "추론") + " " + number(r.reasoning),
              tr("Input", "입력") + " " + number(r.input_tokens),
              tr("Output", "출력") + " " + number(r.output_tokens),
            ]
          : [
              r.provider + " / " + r.model,
              r.encoding,
              number(r.response_bytes) + " B",
              number(r.elapsed_ms) + " ms",
              tr("Request tokens (est.)", "요청 토큰 추정치") +
                " " +
                number(r.request_tokens),
            ];
        row.append(head, el("p", extra.join(" · ")), detail);
        history.append(row);
      }
      before = page.before;
      more.hidden = before === null;
      history.hidden = !history.childElementCount;
    }
    async function load(next = false) {
      const token = ++revision;
      const model = kind.value === "model";
      more.disabled = true;
      status.textContent = tr("Loading…", "불러오는 중…");
      if (!next) {
        history.replaceChildren();
        stats.replaceChildren();
        breakdown.replaceChildren();
        more.hidden = true;
      }
      try {
        const [summary, page] = await Promise.all([
          next
            ? null
            : api<Summary>("usage-summary", {
                ...filter(),
                group_by: group.value,
                limit: 12,
              }),
          api<History>("usage-history", {
            ...filter(),
            limit: 15,
            ...(next ? { before } : {}),
          }),
        ]);
        if (signal.aborted || token !== revision) return;
        if (summary) draw(summary, model);
        append(page, model);
        status.textContent = "";
      } catch (error) {
        if (!signal.aborted && token === revision)
          status.textContent = String(error);
      } finally {
        if (token === revision) more.disabled = false;
      }
    }
    kind.onchange = () => {
      group.value = kind.value === "model" ? "provider_model" : "operation";
      void load();
    };
    days.onchange = group.onchange = refresh.onclick = () => void load();
    more.onclick = () => void load(true);
    void load();
  }
}
