import { api } from "@/api/client";

/**
 * ИИ-видео (app/aivideo*.py): проект, где ролик рисуется с нуля. Этапы refs → blocking (3D-макет, 0 ₽) →
 * keyframes (пары: старт + конец плана) → voice → video (первый+последний кадр): оценка (бесплатно) →
 * карточка владельцу с суммой → «Разрешить» → генерация → сборка в холст-клип.
 */

/** explainer — этап объяснялок (app/explainer.py): позы маскота, лист, озвучка ролика; stories — этап историй
 * (app/stories.py): сцены, листы актёров, плиты локаций, кадр стиля, озвучка эпизода. */
/** sheets — лист персонажа из видео-поворота (app/aivideo_turnsheet.py): 5 ракурсов + лицо, своя карточка. */
export type Stage = "refs" | "blocking" | "keyframes" | "voice" | "video" | "explainer" | "stories" | "sheets";

export interface VideoQaIssue {
  what: string;
  detail: string;
  at?: number;
}

/** Проверка готового видео плана Gemini-зрением: счёт, дизайн, опора, склейки, конечное состояние. */
export interface VideoQa {
  kind: "video_qa";
  ok: boolean;
  score: number;
  issues: VideoQaIssue[];
  note?: string;
  /** Оценка дубля по пунктам (лица, руки, движение, тот же вид), надписи в кадре (≤ 3), что исправить. */
  rubric?: Partial<Record<"faces" | "hands" | "motion" | "appearance", number>>;
  text_present?: boolean;
  fix?: string;
  checked_at?: string;
  error?: string;
}

/** Локальная проверка дубля без нейросетей (app/aivideo_takecheck.py): строки ✗ / ! / ✓, обрезка, оценка. */
export interface TakeCheck {
  ok: boolean;
  verdict: "✗" | "!" | "✓";
  lines: { mark: "✗" | "!" | "✓"; code: string; text: string; at?: number }[];
  trim: { head_frames: number; tail_sec: number };
  score: number;
  checked_at?: string;
}

/** Дубль видео плана (app/aivideo_takes.py): оценка Gemini (с поправкой на ✗) или локальная. */
export interface Take {
  ref_id: number;
  version: number;
  take: number;
  rescue: boolean;
  selected: boolean;
  stale: boolean;
  url: string | null;
  score: number | null;
  source: "gemini" | "local" | "none";
  verdict: "✗" | "!" | "✓" | null;
  fix: string;
  lines: TakeCheck["lines"];
  rubric: Partial<Record<"faces" | "hands" | "motion" | "appearance", number>>;
  text_present: boolean;
}

/** Замечание проверки плана до оплаты (app/aivideo_continuity.py plan_check). */
export interface PlanCheck {
  idx: number;
  level: "error" | "warn" | "info";
  what: string;
  detail: string;
}

/** Строка таблицы непрерывности: одна и та же внешность и одежда во всех промптах (с плана outfit_since). */
export interface TableEntry {
  id: string;
  name: string;
  appearance: string;
  outfit: string;
  outfit_since: number;
  look: string;
}

/** Настройки против артефактов (app/aivideo_options.py). */
export interface AntiArtifact {
  tail_cut_sec: number;
  takes: number;
  takes_mode: "fixed" | "rescue";
  take_threshold: number;
  film_anchor: boolean;
  cut_by_default: boolean;
  face_min_px: number;
}

export interface AivRef {
  id: number;
  target_type: string;
  target_id: number;
  kind: string;
  slot: string;
  version: number;
  asset_id: number | null;
  selected: boolean;
  stale: boolean;
  /** Проверка постоянства < 6: персонаж не похож на канон — решить, перерисовать ли. */
  needs_review?: boolean;
  url: string | null;
  prompt: string;
  takecheck?: TakeCheck | null;
  score:
    | { min?: number | null; characters?: { id: string; score: number; differences: string }[]; error?: string }
    | VideoQa
    | null;
}

export interface AivLook {
  id: number;
  slug: string;
  name: string;
  outfit_text: string;
  beat: string;
  refs: AivRef[];
}

export interface AivCharacter {
  id: number;
  slug: string;
  name: string;
  origin: "invented" | "owner";
  identity_card: string;
  /** Голос TTS: provider gemini (бесплатно) | polza (платно) | none; style — как говорит (только gemini). */
  voice: { provider?: string; model?: string; voice?: string; style?: string; sfx?: string };
  /** voice — говорит (TTS), sfx — звуки пака вместо слов (по эмоции реплики), none — молчит. */
  speech: "voice" | "sfx" | "none";
  speech_captions: boolean;
  notes?: string;
  /** Физические ограничения — дословно в кадры, видео и проверку видео («плоский диск на полу»). */
  constraints?: string;
  /** Манекен блокинга: human | disc | quadruped | small (пусто — по карте). */
  stand_in?: string;
  looks: AivLook[];
  refs: AivRef[];
}

export interface AivLocation {
  id: number;
  slug: string;
  name: string;
  description: string;
  refs: AivRef[];
}

export interface AivStyle {
  project_id: number;
  style_kind: "anime" | "photoreal";
  style_label: string;
  passport_text: string;
  palette: string[];
  negative_text: string;
  image_model: string;
  provider: string;
  video_provider: string;
  video_model: string;
  /** false — модель не задана: по режиму серии (качество — seedance-2, черновик — hailuo-3-max). */
  video_model_set?: boolean;
  video_caps?: { label?: string; first_last?: boolean; exclusive?: boolean; min?: number; max?: number };
  video_resolution: "480p" | "720p" | "1080p";
  quality: "draft" | "quality";
  quality_label: string;
  month_cap_rub: number | null;
  captions_style: string;
  music_track_id: number | null;
  antiartifact?: AntiArtifact;
}

export interface Budget {
  enabled: boolean;
  provider: string;
  paid: boolean;
  price_checked: string;
  run_cap_rub: number;
  month: { spent_rub: number; cap_rub: number; reserved_rub: number };
  all_projects_month: { spent_rub: number; cap_rub: number; reserved_rub: number };
  total_spent_rub: number;
  episode?: { spent_rub: number; cap_rub: number; reserved_rub: number; quality: string };
}

export interface StageCard {
  id: number;
  status: string;
  stage: Stage;
  script_id: number | null;
  amount_rub: number;
  count: number;
  model: string;
  title: string;
  question: string;
  spent_rub: number;
  decided_by: string;
  jobs: Record<string, number>;
  /** Сеть: точно не оплачено — «Повторить» без новой карточки. */
  retryable?: number;
}

export interface ShotState {
  characters?: { id: string; pose?: string; facing?: string; position?: string; holding?: string; clothing?: string }[];
  props?: { name: string; state: string; count?: number }[];
}

export interface Continuity {
  ok: boolean;
  chain?: boolean;
  score?: number;
  mismatches?: { what: string; detail: string; check?: "cut" | "pair" }[];
  note?: string;
  checked_at?: string;
  checks?: ("cut" | "pair")[];
}

export interface ContinuityFlag {
  idx: number;
  shot_id: number;
  ok: boolean;
  score: number | null;
  mismatches: { what: string; detail: string }[];
  outdated: boolean;
  chain: boolean;
}

export interface Shot {
  id: number;
  idx: number;
  duration: number;
  location: string;
  cast: { id: string; look: string; action: string }[];
  camera: { move: string; shot?: string; angle?: string; lens?: number };
  dialogue: { who: string; text: string; emotion?: string }[];
  action: string;
  image_prompt: string;
  transition_in: string;
  lipsync: boolean;
  locked: boolean;
  needs_motion: boolean;
  motion_prompt: string;
  sound: string;
  state: ShotState;
  /** Состояние на КОНЕЦ плана (конечный кадр). */
  end_state?: ShotState;
  end_state_effective?: ShotState;
  continues_from_prev: boolean;
  video_in: number | null;
  video_out: number | null;
  continuity: Continuity | null;
  keyframes?: AivRef[];
  endframes?: AivRef[];
  /** Действующий стартовый кадр: свой или конечный кадр прошлого плана (start_shared_from — его idx). */
  start_frame?: AivRef | null;
  start_shared_from?: number | null;
  end_frame?: AivRef | null;
  blocking_frames?: { start: AivRef | null; end: AivRef | null };
  blocking?: { source?: string } | null;
  video_qa?: VideoQa | null;
  videos?: AivRef[];
  line_audio?: AivRef[];
  spent_rub?: number;
  warnings?: string[];
  needs_review?: boolean;
  review_note?: string;
  /** Таблица непрерывности плана, замечания до оплаты, дубли видео, локальная проверка выбранного видео. */
  table?: TableEntry[];
  plan_check?: PlanCheck[];
  takes?: Take[];
  take_check?: TakeCheck | null;
}

export interface Script {
  id: number;
  project_id: number;
  episode_no: number;
  title: string;
  logline: string;
  brief: string;
  duration_target: number;
  duration_total: number;
  quality: string;
  status: string;
  clip_plan_id: number | null;
  shots_count?: number;
  shots?: Shot[];
  budget?: Budget;
  approvals?: StageCard[];
  warnings?: string[];
  video_review?: { shot_id: number; idx: number; ref_id: number; issues: VideoQaIssue[]; note: string }[];
  plan_check?: PlanCheck[];
  antiartifact?: AntiArtifact;
}

export interface Overview {
  project: { id: number; name: string; kind: string; description: string };
  style: AivStyle;
  style_refs: AivRef[];
  characters: AivCharacter[];
  locations: AivLocation[];
  scripts: Script[];
  budget: Budget;
  approvals: StageCard[];
  jobs: Record<string, number>;
}

export interface EstimateItem {
  label: string;
  estimate_rub: number;
  target_type: string;
  target_id: number;
  ref_kind: string;
}

export interface Estimate {
  stage: Stage;
  stage_label: string;
  count: number;
  total_rub: number;
  paid: boolean;
  items: EstimateItem[];
  problems: string[];
  blocked?: string[];
  notes?: string[];
  continuity?: ContinuityFlag[];
  video_qa?: { idx: number; shot_id: number; ref_id: number; ok: boolean; score: number; issues: VideoQaIssue[] }[];
  modes?: string[];
  model?: string;
  plan_check?: PlanCheck[];
  note: string;
}

export interface BlockingView {
  shot_id: number;
  idx: number;
  source: "gemini" | "auto" | "agent" | "owner";
  outdated: boolean;
  spec: Record<string, unknown>;
  scenes_override: Record<string, unknown>;
  legend: string;
  cast: { id: string; name: string; stand_in: string; color: string; color_name: string }[];
  frames: { start: AivRef | null; end: AivRef | null };
  scenes?: { start: unknown; end?: unknown };
}

export interface StageResult {
  ok: boolean;
  // in_progress — то же уже заказано (ждёт «Разрешить» или идёт): второй раз не заказано, см. note
  // approved — разрешила настройка проекта «Тратить без подтверждения»: note говорит сумму
  status: "done" | "awaiting_approval" | "approved" | "nothing" | "in_progress";
  approval_id?: number;
  duplicate?: boolean; // повтор запроса: возвращена уже ждущая карточка, вторая не создана
  estimate: Estimate;
  note: string;
}

export const CAMERA_MOVES = [
  "static", "push_in", "pull_out", "pan_left", "pan_right", "tilt_up", "tilt_down",
  "parallax_push", "orbit", "float", "dolly_zoom", "tilt_reveal",
] as const;

export const CAMERA_LABEL: Record<string, string> = {
  static: "статика", push_in: "наезд", pull_out: "отъезд", pan_left: "панорама влево",
  pan_right: "панорама вправо", tilt_up: "вверх", tilt_down: "вниз", parallax_push: "3D-наезд",
  orbit: "облёт", float: "дыхание", dolly_zoom: "Хичкок", tilt_reveal: "раскрытие",
};

export const STAGE_LABEL: Record<Stage, string> = {
  refs: "Референсы", blocking: "Блокинг", keyframes: "Кадры", voice: "Озвучка", video: "Видео",
  explainer: "Объяснялка",
  stories: "История",
  sheets: "Лист из поворота",
};

/** Видеомодели (app/aivideo_providers.py VIDEO_LIMITS): "" — по режиму серии. */
export const VIDEO_MODELS: [string, string][] = [
  ["", "Видео: по режиму (качество — Seedance 2.0, черновик — H3 Max)"],
  ["bytedance/seedance-2", "Seedance 2.0 — качество, 1-й+посл. кадр, 27,7 ₽/с"],
  ["minimax/hailuo-3-max", "MiniMax H3 Max — черновик, 1-й+посл. кадр, 9,1 ₽/с, от 5 с"],
  ["bytedance/seedance-2-5", "Seedance 2.5 — лучшая, 42,5 ₽/с"],
  ["bytedance/seedance-2-fast", "Seedance 2 fast — 22,3 ₽/с"],
  ["grok-imagine-video-1-5", "Grok Imagine 1.5 — только старт, без звука, 3 ₽/с"],
];

export const aivKey = (projectId: number) => ["channel-projects", String(projectId), "ai-video"] as const;
export const aivScriptKey = (scriptId: number) => ["ai-video", "script", String(scriptId)] as const;

export const aivApi = {
  overview: (projectId: number) => api.get<Overview>(`/api/projects/${projectId}/ai-video`),
  updateStyle: (projectId: number, patch: Partial<AivStyle> & { palette?: string[] }) =>
    api.patch<AivStyle>(`/api/projects/${projectId}/ai-video`, patch),
  addCharacter: (projectId: number, body: Partial<AivCharacter>) =>
    api.post<AivCharacter>(`/api/projects/${projectId}/ai-video/characters`, body),
  editCharacter: (id: number, body: Partial<AivCharacter>) => api.patch<AivCharacter>(`/api/ai-video/characters/${id}`, body),
  deleteCharacter: (id: number) => api.del(`/api/ai-video/characters/${id}`),
  addLook: (characterId: number, body: { name: string; outfit_text: string; beat?: string }) =>
    api.post<AivCharacter>(`/api/ai-video/characters/${characterId}/looks`, body),
  deleteLook: (id: number) => api.del(`/api/ai-video/looks/${id}`),
  uploadCharacterRef: (id: number, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return api.form<AivRef>(`/api/ai-video/characters/${id}/upload`, fd);
  },
  addLocation: (projectId: number, body: { name: string; description: string }) =>
    api.post<AivLocation>(`/api/projects/${projectId}/ai-video/locations`, body),
  editLocation: (id: number, body: { name?: string; description?: string }) =>
    api.patch<AivLocation>(`/api/ai-video/locations/${id}`, body),
  deleteLocation: (id: number) => api.del(`/api/ai-video/locations/${id}`),
  addScript: (projectId: number, body: { brief?: string; title?: string; duration_target?: number; quality?: string }) =>
    api.post<Script>(`/api/projects/${projectId}/ai-video/scripts`, body),
  script: (scriptId: number) => api.get<Script>(`/api/ai-video/scripts/${scriptId}`),
  editScript: (scriptId: number, patch: Record<string, unknown>) => api.patch<Script>(`/api/ai-video/scripts/${scriptId}`, patch),
  writeScript: (scriptId: number, brief?: string) => api.post<Script>(`/api/ai-video/scripts/${scriptId}/write`, { brief }),
  editShot: (shotId: number, patch: Record<string, unknown>) => api.patch<Shot>(`/api/ai-video/shots/${shotId}`, patch),
  estimate: (projectId: number, stage: Stage, scriptId?: number, items?: string[]) =>
    api.post<Estimate>(`/api/projects/${projectId}/ai-video/estimate`, { stage, script_id: scriptId, items }),
  request: (projectId: number, stage: Stage, scriptId?: number, items?: string[]) =>
    api.post<StageResult>(`/api/projects/${projectId}/ai-video/request`, { stage, script_id: scriptId, items }),
  regenerate: (refId: number, note?: string) => api.post<StageResult>(`/api/ai-video/refs/${refId}/regenerate`, { note }),
  regenerateTarget: (target: string) => api.post<StageResult>(`/api/ai-video/targets/regenerate`, { target }),
  select: (refId: number) => api.post<AivRef>(`/api/ai-video/refs/${refId}/select`),
  checkContinuity: (scriptId: number) =>
    api.post<{ ok: boolean; skipped?: boolean; flagged?: number[]; note: string }>(`/api/ai-video/scripts/${scriptId}/continuity`),
  check: (refId: number) => api.post<{ ok: boolean; skipped?: boolean; note: string }>(`/api/ai-video/refs/${refId}/check`),
  takeCheck: (refId: number) => api.post<TakeCheck>(`/api/ai-video/refs/${refId}/take-check`),
  reshoot: (shotId: number) => api.post<StageResult>(`/api/ai-video/shots/${shotId}/reshoot`),
  updateAntiArtifact: (projectId: number, patch: Partial<AntiArtifact>) =>
    api.patch<AntiArtifact>(`/api/projects/${projectId}/ai-video/antiartifact`, patch),
  checkVideo: (refId: number) =>
    api.post<{ ok: boolean; skipped?: boolean; needs_review?: boolean; note: string }>(`/api/ai-video/refs/${refId}/check-video`),
  blocking: (shotId: number, scenes = false) =>
    api.get<BlockingView>(`/api/ai-video/shots/${shotId}/blocking${scenes ? "?scenes=true" : ""}`),
  setBlocking: (shotId: number, body: { spec?: unknown; scenes?: unknown; rewrite?: boolean }) =>
    api.patch<BlockingView>(`/api/ai-video/shots/${shotId}/blocking`, body),
  decide: (approvalId: number, action: "approve" | "reject", comment = "") =>
    api.post(`/api/ai-video/approvals/${approvalId}/decide`, { action, comment }),
  run: (approvalId: number) => api.post(`/api/ai-video/approvals/${approvalId}/run`, { confirm: true }),
  retryCard: (approvalId: number) => api.post<{ retried: number[] }>(`/api/ai-video/approvals/${approvalId}/retry`),
  assemble: (scriptId: number, body: { music_track_id?: number; captions_style?: string } = {}) =>
    api.post<{ clip_id: number; duration: number; video_shots?: number; editor_url: string; notes: string[] }>(
      `/api/ai-video/scripts/${scriptId}/assemble`, body),
  ledger: (projectId: number) =>
    api.get<{ ledger: { id: number; created_at: string; stage: string; model: string; amount_rub: number; source: string; label: string; note: string }[]; budget: Budget }>(
      `/api/projects/${projectId}/ai-video/ledger`),
};
