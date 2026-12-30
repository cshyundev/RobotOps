// Wire formats shared with viewer.py, camera.py and review.py.
type Vec2 = [number, number];
type Vec3 = [number, number, number];
type Sample = number | null;
type Point = Sample[] | null | undefined;
type Pose = [
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
];
type LinkRow = [
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
  number,
];
type Series<T> = (T | null)[];
type Optics =
  | { model: "pinhole"; size: Vec2 }
  | { model: "fisheye"; size: Vec2; D: number[]; fov_deg: number }
  | { model: "equirectangular"; size?: Vec2 };
type Lens = Optics & {
  name: string;
  K?: Series<number[]>;
  poses?: Series<Pose>;
};
type FrustumObject = ReturnType<typeof Frustum.build> & {
  frameImage?: HTMLImageElement;
};
interface LensState {
  spec: Lens;
  index: number;
  color: string;
  K?: number[] | null;
  obj?: FrustumObject;
}
type Edges = [string, string][];
interface Hand {
  root: string;
  points: Record<string, Point[]>;
  edges: Edges;
}
interface Rig {
  matrix: Record<string, LinkRow[]>;
  parts: { link: string; v: number[]; f: number[] }[];
  edges: Edges;
  warnings: string[];
}
interface EpisodeInfo {
  id: string;
  family: string;
  title: string;
}
interface Check {
  key: string;
  status: "FAIL" | "WARN" | "SKIP" | "PASS";
  count: number;
  note: string;
  frames: number[];
}
interface Episode extends EpisodeInfo {
  streams?: Streams.Stream[];
  workspace?: Workspace.Info;
  view_info?: Views.Info;
  cloud?: Vec3[] | null;
  cloud_parts?: { name: string; count: number }[];
  point_count?: number | null;
  t: Sample[];
  time_origin: string | null;
  clock: string;
  cameras: string[];
  revision: string;
  audit_warning?: string;
  labels: { label: string; start_ms: number; end_ms: number }[];
  paths: Record<string, Point[]>;
  signals: Record<string, Sample[][]>;
  exact_integers: Record<string, string[][]>;
  checks: Check[];
  hands: Hand[];
  calibration: { items: Lens[]; warnings: string[] };
  robot: boolean;
  frame_batch?: boolean;
}
interface Registration {
  name: string;
  episodes: number;
  declared?: number;
  status: string;
  expected_kind?: string;
  kind: string;
  conflicts?: number;
  missing?: number;
  not_local?: number;
}
interface Photo {
  id: string;
  revision: string;
  name: string;
  im: HTMLImageElement;
  lab: HTMLSpanElement;
  canvas: HTMLCanvasElement;
  caption: string;
  frame?: number;
}
interface PhotoJob {
  playback: boolean;
  index: number;
  cancel: (() => void)[];
  aborted?: boolean;
  images?: Promise<(HTMLImageElement | null)[]>;
  replace?: number;
  slow?: number;
}
type PhotoGroup = Photo[] & {
  job?: PhotoJob | null;
  want?: number;
  ahead?: PhotoJob;
  preview?: boolean;
};
type Panel = "near" | "review" | "jobs";
type Reference = Record<string, string | number>;
interface Issue extends Check {
  id: string;
  title: string;
  available: boolean;
  revision?: string;
  frame_offset: number;
}
interface ReviewReport {
  revision: string;
  updated: number | null;
  total: number;
  completed: number;
  rows: number;
  checks: Record<string, number>;
  deep: boolean;
  state: string;
  presentation_episodes?: number;
  unreadable?: number;
  consistent?: boolean;
  html_changed?: boolean;
  without_digest?: number;
  complete?: boolean;
  issues: Issue[];
}
interface Prediction {
  step: number;
  episode: string;
  camera: string | null;
  task: string;
  device: string;
  cache_hit: boolean;
  sealed: boolean;
  frames: number[];
  foreground_pixels?: number[];
  prediction: number;
  result: string;
}
interface HistoryPage {
  total: number;
  matched: number;
  states: Record<string, number>;
  offset: number;
  limit: number;
  missing_model_packages: string[];
  jobs: {
    id: string;
    title: string;
    status: string;
    step: number;
    total: number;
    created: string;
    waiting_for_models?: boolean;
    error?: string;
    outputs: Prediction[];
  }[];
}
interface Nearby {
  reference: { cam: string; frame: number };
  warnings?: string[];
  results: (EpisodeInfo & {
    cam: string;
    frame: number;
    revision: string;
    similarity: number;
  })[];
}
interface Reports {
  reports: Record<string, ReviewReport>;
}
interface SourceCheck {
  sources: { matched: number; differences: { id: string; reason: string }[] };
}
interface SearchFrame extends EpisodeInfo {
  cam: string;
  frame: number;
  thumb: string;
}
declare const __DATA__: SearchFrame[],
  __NEIGHBORS__: [number, number][][],
  __OMITTED__: number;
declare const __RESEARCH_DATA__: {
  source: string;
  rows: { kind: string; file: string; location?: string; name: string }[];
};
