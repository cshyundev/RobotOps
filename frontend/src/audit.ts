(() => {
  "use strict";
  const reportLabel = (en: string, ko: string) =>
    document.documentElement.lang === "ko" ? ko : en;
  const get = <I extends keyof AuditTags>(id: I) =>
    document.getElementById(id) as HTMLElementTagNameMap[AuditTags[I]];
  type Entry = {
    family: string;
    id: string;
    clock: string;
    n: number;
    checks: Check[];
  };
  const doc: {
    episodes: Entry[];
    audit: { completed: number; deep: boolean };
  } = JSON.parse(get("audit").textContent!);
  const q = get("q"),
    family = get("family"),
    statusBox = get("status"),
    list = get("results");
  const states = ["FAIL", "WARN", "PASS", "SKIP"];
  const number = (n: number) => n.toLocaleString(document.documentElement.lang);
  const make = <K extends keyof HTMLElementTagNameMap>(
    tag: K,
    text?: string,
    cls = "",
  ) => {
    const e = document.createElement(tag);
    if (text !== undefined) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  };
  const labels = [...new Set(doc.episodes.map((ep) => ep.family))].sort();
  for (const name of labels) family.add(new Option(name, name));
  function ranges(frames: number[]) {
    const out = [];
    for (let i = 0; i < frames.length; i++) {
      const a = frames[i];
      while (i + 1 < frames.length && frames[i + 1] === frames[i] + 1) i++;
      out.push(a === frames[i] ? String(a) : a + "–" + frames[i]);
    }
    return out.join(", ");
  }
  function checkCard(c: Check) {
    const card = make("div", undefined, "check");
    card.append(
      make("b", c.status, c.status),
      make("strong", c.key),
      make("span", c.note),
    );
    if (c.count)
      card.append(
        make(
          "p",
          reportLabel("Flagged ", "문제 ") +
            number(c.count) +
            reportLabel(" rows ·　", "행 ·　") +
            ranges(c.frames),
        ),
      );
    return card;
  }
  function episode(ep: Entry) {
    const d = make("details"),
      head = make("summary"),
      badges = make("div", undefined, "badges");
    const counts: Record<string, number> = {};
    for (const c of ep.checks) counts[c.status] = (counts[c.status] || 0) + 1;
    for (const s of states)
      if (counts[s])
        badges.append(make("span", s + " " + number(counts[s]), s));
    head.append(
      make("strong", ep.id),
      make(
        "small",
        ep.family +
          " · " +
          number(ep.n) +
          reportLabel(" rows · ", "행 · ") +
          (ep.clock || reportLabel("No timing data", "시각 정보 없음")),
      ),
      badges,
    );
    d.append(head);
    d.ontoggle = () => {
      if (d.open && d.childElementCount === 1) {
        for (const s of states)
          for (const c of ep.checks) if (c.status === s) d.append(checkCard(c));
      }
      toggleLabel();
    };
    return d;
  }
  let selected: Entry[] = [];
  function toggleLabel() {
    get("toggle").textContent = list.querySelector("details:not([open])")
      ? reportLabel("Expand all", "모두 펼치기")
      : reportLabel("Collapse all", "모두 접기");
  }
  function filter() {
    const needle = q.value.trim().toLowerCase(),
      status = statusBox.value;
    selected = [];
    let checks = 0,
      frames = 0;
    for (const ep of doc.episodes) {
      if (family.value && ep.family !== family.value) continue;
      const match = [ep.id, ep.family].some((t) =>
        t.toLowerCase().includes(needle),
      );
      const included = ep.checks.filter((c) => {
        if (
          status === "ISSUES"
            ? !["FAIL", "WARN"].includes(c.status)
            : status !== "ALL" && status !== c.status
        )
          return false;
        return (
          match || [c.key, c.note].some((t) => t.toLowerCase().includes(needle))
        );
      });
      if (included.length) {
        selected.push({ ...ep, checks: included });
        checks += included.length;
        for (const c of included) frames += c.count;
      }
    }
    list.replaceChildren(...selected.map(episode));
    get("found").textContent =
      number(selected.length) +
      " / " +
      number(doc.audit.completed) +
      reportLabel(" recordings · Checks ", "편　·　검사 ") +
      number(checks) +
      reportLabel(" checks · Flagged rows ", "건　·　문제 행 ") +
      number(frames) +
      reportLabel("", "개");
    get("empty").hidden = !!checks;
    get("download").disabled = get("toggle").disabled = !checks;
    toggleLabel();
  }
  q.oninput = family.onchange = statusBox.onchange = filter;
  get("reset").onclick = () => {
    q.value = family.value = "";
    statusBox.value = "ALL";
    filter();
    q.focus();
  };
  get("toggle").onclick = () => {
    const open = !!list.querySelector("details:not([open])");
    for (const d of list.querySelectorAll("details")) d.open = open;
    toggleLabel();
  };
  get("download").onclick = () => {
    const data = {
      ...doc,
      filters: {
        status: statusBox.value,
        family: family.value,
        query: q.value.trim(),
      },
      episodes: selected,
    };
    const a = make("a");
    a.download =
      "robotops-" +
      (doc.audit.deep ? "deep" : "quick") +
      "-" +
      statusBox.value.toLowerCase() +
      ".json";
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(data, null, 2) + "\n"], {
        type: "application/json",
      }),
    );
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  };
  filter();
})();
