// Results live on the data owner. Render only the row committed by the RGB player.
namespace Derived {
  export type Target = { result: string; display: "side" | "overlay" };
  type Info = {
    release: string;
    episode: string;
    digest: string;
    result: string;
    camera: string;
    operator: { title: string; output: string };
    available: number[];
  };
  export type Layer = Target & { info: Info };
  let active: Layer | undefined,
    image: HTMLImageElement | undefined,
    caption: HTMLElement | undefined;

  export function source() {
    if (!e?.id.startsWith("ws:")) return;
    const [, release, episode] = e.id.split(":");
    return { release, episode };
  }
  export function layer() {
    return active;
  }
  export function side() {
    return active?.display === "side";
  }
  export function set(value?: Layer) {
    image = undefined;
    caption = undefined;
    active = value;
  }
  export async function resolve(q: Target) {
    const info = await Proposal.post<Info>("derived-info", { id: q.result });
    if (
      e?.id !== "ws:" + info.release + ":" + info.episode ||
      info.digest !== e.revision ||
      !e.cameras.includes(info.camera)
    )
      throw Error("Open the matching recording and revision first.");
    if (q.display === "overlay" && info.operator.output === "embedding")
      throw Error("Feature vectors need side by side display.");
    return { ...q, info };
  }
  export function mount() {
    image = undefined;
    caption = undefined;
    if (!active) return;
    const owner = photos.find((p) => p.name === active?.info.camera)?.im
      .parentElement;
    if (!owner) return;
    const box = side() ? el("div") : owner;
    image = el("img");
    image.id = "derivedImage";
    image.alt = active.info.operator.title;
    caption = el("span", active.info.operator.title);
    caption.className = "derived-title";
    if (side()) {
      $("photos").classList.add("multi");
      $("photos").append(box);
    } else {
      image.style.opacity = "0.52";
      image.style.pointerEvents = "none";
      caption.style.top = "32px";
    }
    box.append(image, caption);
  }
  // Decode off screen alongside RGB. The group commit decides whether this
  // sample is still current, including during scrub, camera changes and undo.
  export async function prepare(job: PhotoJob) {
    const frame = job.index,
      current = active;
    if (!current || !image || !current.info.available.includes(frame)) return;
    const request = new AbortController();
    job.cancel.push(() => request.abort());
    try {
      const data = await Proposal.post<{ image: string }>(
        "derived-frame",
        { result: current.result, frame },
        request.signal,
      );
      const decoded = new Image();
      decoded.src = "data:image/png;base64," + data.image;
      await decoded.decode();
      return decoded;
    } catch (err) {
      return String(err);
    }
  }
  export function paint(
    frame: number,
    sample: Awaited<ReturnType<typeof prepare>>,
    missing: boolean,
  ) {
    if (!image || !caption || !active) return;
    const text = active.info.operator.title + " · " + frame;
    if (missing || !sample || typeof sample === "string") {
      image.removeAttribute("src");
      delete image.dataset.frame;
      caption.textContent = missing
        ? "RGB unavailable"
        : typeof sample === "string"
          ? sample
          : text + (isKorean ? " · 미계산" : " · Not sampled");
      return;
    }
    sample.style.cssText = image.style.cssText;
    sample.alt = image.alt;
    sample.id = image.id;
    sample.dataset.frame = String(frame);
    image.replaceWith(sample);
    image = sample;
    caption.textContent = text;
  }
}
