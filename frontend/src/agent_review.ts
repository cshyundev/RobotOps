// Render normalized owner plans, never provider-supplied markup.
namespace AgentReview {
  export type Plan = {
    plan: string;
    confirm: string;
    request: {
      title?: string;
      path?: string;
      camera?: string;
      mode?: string;
      box?: number[];
      stride?: number;
      catalog_ids?: string[];
      parents?: string[];
      release?: string;
      ttl?: string;
      episodes?: string[];
      window?: { start_s: number; end_s: number };
    };
    estimate: {
      target: string;
      consumes_drafts?: number;
      compute: string;
      operator?: { title: string; model: string; unit: string; output: string };
      engine?: { device: string; revision: string };
      first: number;
      last: number;
      frames: number;
      units: number;
      indexed: number;
      episodes: number;
      files: number;
      source_bytes: number;
      max_output_bytes: number | null;
      free_bytes: number | null;
    };
  };
  const tr = (en: string, ko: string) => (isKorean ? ko : en);
  function size(bytes: number) {
    if (bytes < 1024) return bytes + " B";
    const units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"];
    let k = 0;
    while (bytes >= 1024 && k < units.length - 1) {
      k++;
      bytes /= 1024;
    }
    return bytes.toFixed(1) + " " + units[k];
  }
  export function details(review: HTMLElement, req: unknown) {
    const card = el("details");
    card.append(
      el("summary", tr("Request details", "요청 상세")),
      el("pre", JSON.stringify(req, null, 2)),
    );
    review.append(card);
  }
  export function summarize(review: HTMLElement, plan: Plan) {
    const { estimate: est, request: req } = plan;
    const grid = el("dl", undefined, "plan-summary");
    const row = (name: string, value: string) =>
      grid.append(el("dt", name), el("dd", value));
    if (est.operator && est.engine) {
      review.append(el("strong", est.operator.title), grid);
      row(tr("Target", "대상"), est.target + " · " + req.camera);
      row(
        tr("Compute", "연산"),
        (remoteMachine || ui("Local")) +
          " · " +
          est.engine.device.toUpperCase() +
          " · " +
          req.mode,
      );
      row(
        tr("Model", "모델"),
        est.operator.model + " · " + est.engine.revision.slice(0, 10),
      );
      row(
        tr("Frames", "프레임"),
        est.first + " – " + est.last + " · " + est.frames,
      );
      if (req.box) row("ROI", req.box.join(", "));
      if (req.stride) row(tr("Stride", "간격"), String(req.stride));
      row(
        tr("Indexed", "기존 결과"),
        est.indexed + " / " + est.units + " · " + est.operator.unit,
      );
      row(tr("New cache limit", "신규 캐시 상한"), size(est.max_output_bytes!));
      row(
        tr("Output", "출력"),
        est.operator.output +
          " · " +
          size(est.free_bytes!) +
          tr(" free", " 여유"),
      );
      review.append(
        el(
          "p",
          tr(
            "Rechecks cached samples before use. Missing samples use compute and disk on the owner.",
            "캐시를 다시 검증하고 누락된 부분은 소유 머신의 연산 자원과 저장 공간을 사용합니다.",
          ),
        ),
      );
      details(review, req);
      return;
    }
    const count = (n: number, en: string, ko: string) =>
      n + (isKorean ? ko : " " + en + (n === 1 ? "" : "s"));
    if (req.path) {
      review.append(el("strong", req.title), grid);
      row(tr("Folder", "폴더"), req.path);
      row(tr("Recordings", "녹화 수"), String(est.episodes));
      row(
        tr("Source", "원본"),
        size(est.source_bytes) + " · " + count(est.files, "file", "개 파일"),
      );
      review.append(
        el(
          "p",
          tr("Original files stay in place.", "원본 파일은 그대로 유지됩니다."),
        ),
      );
      return;
    }
    const names = req.catalog_ids ?? req.parents ?? [];
    review.append(
      el("strong", req.title || tr("Store release ZIP", "릴리즈 ZIP 저장")),
      grid,
    );
    row(
      tr("Target", "대상"),
      est.target + " · " + (remoteMachine || ui("Local")),
    );
    if (names.length) row(tr("Inputs", "입력"), names.join(", "));
    if (req.episodes?.length)
      row(tr("Episodes", "에피소드"), req.episodes.join(", "));
    if (est.consumes_drafts)
      row(
        tr("Annotations", "어노테이션"),
        tr(
          "Publish and clear the current draft",
          "현재 초안을 발행하고 비웁니다",
        ),
      );
    if (req.window)
      row(
        tr("Window", "구간"),
        req.window.start_s + " – " + req.window.end_s + " s",
      );
    if (req.ttl)
      row(
        tr("Retention", "보관 기간"),
        req.ttl.slice(0, -1) + tr(" idle days", "일 미사용 시 만료"),
      );
    row(
      tr("Verification", "해시 검사"),
      size(est.source_bytes) + " · " + count(est.files, "file", "개 파일"),
    );
    row(
      tr("Storage", "저장"),
      est.max_output_bytes
        ? tr("ZIP limit ", "ZIP 상한 ") +
            size(est.max_output_bytes) +
            " · " +
            size(est.free_bytes!) +
            tr(" free", " 여유")
        : tr("References only", "참조만 저장"),
    );
    review.append(
      el(
        "p",
        count(est.episodes, "recording", "개 녹화") +
          " · " +
          (est.max_output_bytes
            ? tr(
                "Decodes images and compresses on the owner.",
                "소유 머신에서 영상을 디코딩하고 압축합니다.",
              )
            : tr(
                "Original media stays in place.",
                "원본 미디어는 그대로 유지됩니다.",
              )),
      ),
    );
    details(review, req);
  }
}
