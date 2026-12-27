(() => {
  const q = document.getElementById("q") as HTMLInputElement;
  const added = document.getElementById("added") as HTMLInputElement;
  const groups = [
    ...document.querySelectorAll<HTMLDetailsElement & { displayName: string }>(
      "details",
    ),
  ];
  function filter() {
    let total = 0;
    const query = q.value.trim().toLowerCase().split(/\s+/);
    const active = !!query[0] || added.checked;
    for (const group of groups) {
      let found = 0;
      for (const row of group.querySelectorAll<
        HTMLTableRowElement & { searchText: string }
      >(".row")) {
        row.hidden =
          (added.checked && row.dataset.added !== "1") ||
          !query.every((word) => row.searchText.includes(word));
        if (!row.hidden) found++;
      }
      total += found;
      group.hidden = !found;
      group.open = active ? !!found : group.hasAttribute("data-start");
      group.querySelector("summary")!.textContent =
        group.displayName + " · " + found.toLocaleString("ko-KR");
    }
    document.getElementById("count")!.textContent =
      (total
        ? "표시할 세부 항목 " + total.toLocaleString("ko-KR") + "건"
        : active
          ? "조건에 맞는 항목이 없습니다."
          : "세부 항목이 없습니다.") +
      " · 유지된 PASS와 SKIP은 위 통계에만 포함됩니다.";
  }
  groups.forEach((group) => {
    if (group.open) group.dataset.start = "1";
    group.displayName = group
      .querySelector("summary")!
      .textContent!.split(" · ")[0];
    for (const row of group.querySelectorAll<
      HTMLTableRowElement & { searchText: string }
    >(".row")) {
      row.searchText = Array.from(row.cells[0].childNodes, (n) => n.textContent)
        .join(" ")
        .toLowerCase();
    }
  });
  document.getElementById("reset")!.onclick = () => {
    q.value = "";
    added.checked = false;
    filter();
    q.focus();
  };
  q.oninput = filter;
  added.onchange = filter;
  filter();
})();
