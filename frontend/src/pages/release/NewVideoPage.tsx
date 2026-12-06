import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { audioTracksApi, montageAssetsApi } from "@/api/assets";
import { ApiError } from "@/api/client";
import { clipGroupsApi } from "@/api/clipGroups";
import { navApi, navKeys } from "@/api/nav";
import { releaseKeys, releasesApi } from "@/api/releases";
import { useShell } from "@/components/AppShell";
import { Icon } from "@/components/Icon";
import { NewCanvas } from "@/components/NewCanvas";
import { useToast } from "@/components/Toast";
import { EmptyState, Loading, formatDuration } from "@/components/ui";
import { useModules } from "@/hooks/useModules";
import { clipPath, projectPath, releasePath } from "@/lib/paths";
import { useWorkspacePrefs } from "@/lib/workspacePrefs";
import { AiVideoNew } from "@/pages/AiVideoTab";
import { ExplainerNew } from "@/pages/ExplainerTab";
import { AddSource } from "@/pages/VideoListPage";
import { MusicVideoForm } from "@/pages/release/MusicVideoForm";
import { StoryNew } from "@/pages/StoriesTab";
import "@/styles/aivideo.css";
import "@/styles/explainer.css";
import "@/styles/stories.css";
import "@/styles/releases.css";

/**
 * «Новое видео» (решение 16): один путь. Тип определяет шаги, результат всегда клип с одним и тем же экраном. Цены — прикидка
 * по прошлым роликам: настоящая сумма появится на карточке перед платным шагом. Без проекта можно только файл, ссылку и холст.
 */

type TypeKey = "link" | "story" | "aiv" | "3d" | "expl" | "promo" | "frag" | "amv" | "mv" | "canvas" | "top";
type IconName = Parameters<typeof Icon>[0]["name"];
type FormatGroup = "source" | "create";
type TypeCard = { key: TypeKey; group: FormatGroup; title: string; text: string; price: string; icon: IconName; module?: string; paid?: boolean; project?: boolean };

const TYPES: TypeCard[] = [
  { key: "link", group: "source", title: "Ссылка или файл", text: "Стрим, серия, запись. Скачать, распознать, нарезать на клипы.", price: "0 ₽ · файл или ссылка", icon: "film" },
  { key: "frag", group: "source", title: "Мувик под песню", text: "Бои из записей игры под песню, текст по слогам.", price: "0 ₽, локально", icon: "bolt", module: "frag_movie", project: true },
  { key: "amv", group: "source", title: "AMV", text: "Кадры аниме или фильма под песню: сюжет по актам, цвет, ритм.", price: "0 ₽, локально", icon: "film", module: "amv", project: true },
  { key: "top", group: "source", title: "ТОП-N", text: "Лучшие клипы одного видео подряд с номерами.", price: "0 ₽", icon: "star", module: "compilation", project: true },
  { key: "story", group: "create", title: "История", text: "Рассказчик и картинка на фразу. Сценарий, картинки, озвучка.", price: "≈ 87 ₽ за 50 с", icon: "book", module: "stories", paid: true, project: true },
  { key: "aiv", group: "create", title: "ИИ-видео", text: "Ролик с нуля через видео-модели. Сценарий, персонажи, раскадровка.", price: "≈ 468 ₽ за 5 планов", icon: "zap", module: "ai_video", paid: true, project: true },
  { key: "expl", group: "create", title: "Объяснялка", text: "Маскот объясняет тему. Тема, сценарий, позы, озвучка.", price: "≈ 34 ₽", icon: "chat", module: "explainer", paid: true, project: true },
  { key: "3d", group: "create", title: "3D-серия", text: "Blender на этом компьютере: сценарий, режиссура, озвучка, рендер.", price: "0 ₽, локально", icon: "layers", module: "stories", project: true },
  { key: "mv", group: "create", title: "Клип на песню", text: "Своя песня, комикс или рваная бумага: слова в такт, картинки в 2.5D.", price: "≈ 3 ₽ за картинку", icon: "play", module: "music_video", paid: true, project: true },
  { key: "promo", group: "create", title: "Промо приложения", text: "Телефон с записью экрана. Материалы, сборка.", price: "0 ₽", icon: "pad", module: "promo", project: true },
  { key: "canvas", group: "create", title: "Пустой холст", text: "Собрать руками с нуля. Сразу клип.", price: "0 ₽", icon: "image" },
];

const PIN_ALIAS: Record<string, TypeKey> = {
  stream: "link",
  upload: "link",
  vod_watch: "link",
  link: "link",
  story: "story",
  ai_video: "aiv",
  aiv: "aiv",
  series3d: "3d",
  "3d": "3d",
  explainer: "expl",
  expl: "expl",
  promo: "promo",
  frag: "frag",
  amv: "amv",
  music_video: "mv",
  mv: "mv",
  canvas: "canvas",
  top: "top",
};

const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

export function NewVideoPage() {
  const params = useParams();
  const navigate = useNavigate();
  const [search, setSearch] = useSearchParams();
  const { on, ready } = useModules();
  const { uiV2, prefs } = useWorkspacePrefs();
  const { openNewProject } = useShell();
  const nav = useQuery({ queryKey: navKeys.all, queryFn: navApi.get, staleTime: 15_000 });
  const routeProject = Number(params.projectId) || null;
  const queryProject = Number(search.get("project")) || null;
  const [chosen, setChosen] = useState<number | null>(queryProject);
  useEffect(() => {
    if (!routeProject && queryProject !== chosen) setChosen(queryProject);
  }, [routeProject, queryProject]);
  const selectProject = (id: number | null) => {
    setChosen(id);
    setSearch(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (id) next.set("project", String(id));
        else next.delete("project");
        return next;
      },
      { replace: true },
    );
  };
  const projectId = routeProject ?? chosen;
  const project = nav.data?.projects.find((p) => p.id === projectId);
  const asked = search.get("type") as TypeKey | null;
  const cards = TYPES.filter((t) => !t.module || on(t.module));
  const current = cards.find((t) => t.key === asked) ?? cards[0];
  const [group, setGroup] = useState<FormatGroup>(current?.group ?? "source");
  useEffect(() => {
    if (current) setGroup(current.group);
  }, [current?.key]);
  const formRef = useRef<HTMLDivElement>(null);
  const userPickedRef = useRef(false);

  const visibleCards = useMemo(() => {
    if (!uiV2 || prefs.menuMode === "all" || cards.length <= 4) return cards;
    const pinnedKeys = new Set<TypeKey>();
    for (const raw of prefs.pinnedVideoTypes) {
      const mapped = PIN_ALIAS[raw];
      if (mapped) pinnedKeys.add(mapped);
    }
    const picked: TypeCard[] = [];
    for (const c of cards) {
      if (pinnedKeys.has(c.key) && picked.length < 4) picked.push(c);
    }
    for (const c of cards) {
      if (picked.length >= 4) break;
      if (!picked.some((x) => x.key === c.key)) picked.push(c);
    }
    if (current && !picked.some((x) => x.key === current.key)) {
      picked.push(current);
    }
    return picked;
  }, [uiV2, prefs.menuMode, prefs.pinnedVideoTypes, cards, current]);

  useEffect(() => {
    if (userPickedRef.current && asked) {
      userPickedRef.current = false;
      formRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [asked]);

  const pick = (key: TypeKey) => {
    userPickedRef.current = true;
    setSearch(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("type", key);
        return next;
      },
      { replace: true },
    );
  };
  const opened = (to: string) => navigate(to);
  const needsProject = Boolean(current?.project && !projectId);

  let form: ReactNode = null;
  if (needsProject) {
    form = <p className="muted">Этому типу нужен проект: его материалы и бюджет живут там. Выберите проект выше.</p>;
  } else if (current?.key === "link") {
    form = (
      <>
        <p className="muted nv-hint">Скачивание пойдёт в фоне, прогресс в «Очереди задач». Видео ляжет {project ? `в проект «${project.name}»` : "вне проектов"}.</p>
        <AddSource noCanvas projectId={projectId} />
      </>
    );
  } else if (current?.key === "canvas") {
    form = <NewCanvas inline projectId={projectId} />;
  } else if (current?.key === "expl" && projectId) {
    form = <ExplainerNew projectId={projectId} onCreated={(v) => opened(releasePath(`expl-${v.id}`, true))} />;
  } else if ((current?.key === "story" || current?.key === "3d") && projectId) {
    form = <StoryNew projectId={projectId} engine={current.key === "3d" ? "3d" : "images"} onCreated={(e) => opened(releasePath(`story-${e.id}`, true))} />;
  } else if (current?.key === "aiv" && projectId) {
    form = <div className="aiv"><AiVideoNew projectId={projectId} onCreated={(s) => opened(`${releasePath(`aiv-${s.id}`, true)}&sub=script`)} /></div>;
  } else if (current?.key === "promo" && projectId) {
    form = <PromoForm projectId={projectId} />;
  } else if (current?.key === "frag" && projectId) {
    form = <FragMovieForm projectId={projectId} />;
  } else if (current?.key === "amv" && projectId) {
    form = <AmvForm projectId={projectId} />;
  } else if (current?.key === "mv" && projectId) {
    form = <MusicVideoForm projectId={projectId} />;
  } else if (current?.key === "top" && projectId) {
    form = <TopForm projectId={projectId} />;
  }

  if (!ready("series") && nav.isLoading) return <Loading />;
  return (
    <div className="nv">
      <div className="page-title">
        <h1>Новое видео{project ? ` в проекте «${project.name}»` : ""}</h1>
        <div className="page-sub">Выберите, что делаем. Готовое всегда открывается как клип, а записи и видео для работы складываются в файлы проекта.</div>
      </div>
      {routeProject ? null : (
        <div className="field nv-project">
          <span>Проект</span>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <select
              className="input"
              style={{ flex: "1 1 220px" }}
              value={chosen ?? ""}
              onChange={(e) => selectProject(Number(e.target.value) || null)}
            >
              <option value="">Без проекта (только ссылка, файл или холст)</option>
              {(nav.data?.projects ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            {on("series") ? (
              <button type="button" className="btn sm" onClick={openNewProject}>
                ＋ Новый проект
              </button>
            ) : null}
          </div>
          <small className="muted" style={{ fontSize: 12 }}>
            Проект — это канал или сериал: там живут общие герои, стиль, материалы и бюджет.
          </small>
        </div>
      )}
      {uiV2 ? (
        <>
          <div className="nv-group-tabs" role="tablist" aria-label="Способ создания" style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
            <button
              type="button"
              role="tab"
              aria-selected={group === "source"}
              className={`pill${group === "source" ? " on" : ""}`}
              onClick={() => {
                setGroup("source");
                const first = cards.find((c) => c.group === "source");
                if (first && current?.group !== "source") pick(first.key);
              }}
            >
              Из записи / ссылки ({cards.filter((c) => c.group === "source").length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={group === "create"}
              className={`pill${group === "create" ? " on" : ""}`}
              onClick={() => {
                setGroup("create");
                const first = cards.find((c) => c.group === "create");
                if (first && current?.group !== "create") pick(first.key);
              }}
            >
              Создать с нуля ({cards.filter((c) => c.group === "create").length})
            </button>
          </div>
          <div className="nv-grid" role="radiogroup" aria-label="Тип нового видео" style={{ marginBottom: 16 }}>
            {cards
              .filter((t) => t.group === group)
              .map((t) => (
                <button
                  key={t.key}
                  type="button"
                  role="radio"
                  aria-checked={t.key === current?.key}
                  data-type={t.key}
                  className={`nv-card${t.key === current?.key ? " on" : ""}`}
                  onClick={() => pick(t.key)}
                >
                  <span className="nv-card-h">
                    <Icon name={t.icon} size={20} />
                    <b>{t.title}</b>
                    {t.paid ? <span className="tag warn">платно</span> : null}
                  </span>
                  <span className="nv-card-t">{t.text}</span>
                  <small>{t.price}</small>
                </button>
              ))}
          </div>
          {cards.length < TYPES.length ? (
            <div className="nv-v2-toggle-row" style={{ marginBottom: 12 }}>
              <Link to="/settings/modules" className="view-link-btn">
                Часть форматов выключена в «Настройки → Модули» →
              </Link>
            </div>
          ) : null}
          <div className="nv-form" ref={formRef}>
            <h2>{current?.title}</h2>
            {form}
          </div>
        </>
      ) : (
        <>
          <div className="nv-form" ref={formRef}>
            <h2>{current?.title}</h2>
            {form}
          </div>
          <div className="nv-grid" role="radiogroup" aria-label="Тип нового видео">
            {visibleCards.map((t) => (
              <button
                key={t.key}
                type="button"
                role="radio"
                aria-checked={t.key === current?.key}
                data-type={t.key}
                className={`nv-card${t.key === current?.key ? " on" : ""}`}
                onClick={() => pick(t.key)}
              >
                <span className="nv-card-h">
                  <Icon name={t.icon} size={20} />
                  <b>{t.title}</b>
                  {t.paid ? <span className="tag warn">платно</span> : null}
                </span>
                <span className="nv-card-t">{t.text}</span>
                <small>{t.price}</small>
              </button>
            ))}
          </div>
        </>
      )}
      {projectId ? (
        <p className="muted nv-foot">
          Маскоты, миры и персонажи: <Link to={`${projectPath(projectId, "materials")}`}>материалы проекта</Link>.
        </p>
      ) : null}
    </div>
  );
}

/* ---------- ТОП-N ---------- */

function TopForm({ projectId }: { projectId: number }) {
  const toast = useToast();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const videos = useQuery({ queryKey: navKeys.videos(projectId), queryFn: () => navApi.videos(projectId) });
  const list = useMemo(() => (videos.data?.videos ?? []).filter((v) => v.clips >= 2), [videos.data]);
  const [sourceId, setSourceId] = useState<number | null>(null);
  const source = sourceId ?? list[0]?.id ?? null;
  const cards = useQuery({
    queryKey: ["top-form", source],
    queryFn: () => clipGroupsApi.forSource(source as number),
    enabled: source != null,
  });
  const clips = useMemo(
    () =>
      (cards.data?.clips ?? [])
        .filter((c) => !c.hidden)
        .sort((a, b) => Number(b.favorite) - Number(a.favorite) || b.score - a.score),
    [cards.data],
  );
  const [picked, setPicked] = useState<number[] | null>(null);
  const [count, setCount] = useState(5);
  const [title, setTitle] = useState("");
  const [countdown, setCountdown] = useState(true);
  const shown = picked ?? clips.slice(0, count).map((c) => c.id);
  const toggle = (id: number) => setPicked(shown.includes(id) ? shown.filter((x) => x !== id) : [...shown, id]);
  const build = useMutation({
    mutationFn: () => releasesApi.top(source as number, { plan_ids: shown, title: title.trim(), countdown }),
    onSuccess: (r) => {
      toast.success(`ТОП из ${r.clips} клипов, ${Math.round(r.duration)} с` + (r.skipped.length ? `, не влезло ${r.skipped.length} (предел 40 кусков)` : ""));
      qc.invalidateQueries({ queryKey: navKeys.all });
      navigate(clipPath(r.clip_plan_id));
    },
    onError: (e) => toast.error(errText(e, "Компиляция не собралась")),
  });
  if (videos.isLoading) return <Loading />;
  if (!list.length) {
    return <EmptyState icon="🏆" title="Пока не из чего" hint="ТОП-N собирается из клипов одного видео: нужно видео хотя бы с двумя клипами." />;
  }
  return (
    <div className="series-col">
      <div className="series-row">
        <label className="field">
          <span>Из какого видео</span>
          <select
            className="input"
            value={source ?? ""}
            onChange={(e) => {
              setSourceId(Number(e.target.value));
              setPicked(null);
            }}
          >
            {list.map((v) => (
              <option key={v.id} value={v.id}>
                {v.name}, клипов {v.clips}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Сколько клипов</span>
          <select
            className="input"
            value={count}
            onChange={(e) => {
              setCount(Number(e.target.value));
              setPicked(null);
            }}
          >
            {[3, 5, 7, 10].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Название</span>
          <input className="input" value={title} maxLength={100} placeholder={`ТОП-${shown.length} моментов стрима`} onChange={(e) => setTitle(e.target.value)} />
        </label>
      </div>
      <ul className="nv-top">
        {clips.map((c) => (
          <li key={c.id}>
            <label className="aiv-check">
              <input type="checkbox" checked={shown.includes(c.id)} onChange={() => toggle(c.id)} />
              <span>
                {c.favorite ? "★ " : ""}
                {c.name}
              </span>
              <small className="muted">{formatDuration(c.duration_sec)}</small>
            </label>
          </li>
        ))}
      </ul>
      <div className="series-row">
        <label className="aiv-check" title="#N … #1: лучший последним">
          <input type="checkbox" checked={countdown} onChange={(e) => setCountdown(e.target.checked)} /> обратный отсчёт
        </label>
        <button className="btn primary sm" disabled={shown.length < 2 || build.isPending} onClick={() => build.mutate()}>
          {build.isPending ? "Собираю…" : `Собрать ТОП-${shown.length}`}
        </button>
      </div>
      <span className="muted">Клип ляжет в это видео и в список выпусков проекта. Сборка берёт куски из одной записи: ТОП из разных видео пока не умеет.</span>
    </div>
  );
}

/* ---------- Мувик под песню ---------- */

const LYRIC_LANGS: { value: string; label: string }[] = [
  { value: "", label: "язык сам" },
  { value: "ru", label: "русский" },
  { value: "en", label: "английский" },
];

/**
 * Записи игры проекта + песня (из музыки, файлом или ссылкой) + текст песни (по желанию) → переписка чата проекта с
 * плейбуком frag-movie и первым заданием (app/frag_movie.py). Как «Промо»: форма только запускает работу, дальше агент.
 */
function FragMovieForm({ projectId }: { projectId: number }) {
  const toast = useToast();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const videos = useQuery({ queryKey: navKeys.videos(projectId), queryFn: () => navApi.videos(projectId) });
  const tracks = useQuery({ queryKey: ["audio-tracks"], queryFn: audioTracksApi.list, staleTime: 60_000 });
  const list = useMemo(() => (videos.data?.videos ?? []).filter((v) => v.has_file), [videos.data]);
  const [picked, setPicked] = useState<number[]>([]);
  const [title, setTitle] = useState("");
  const [track, setTrack] = useState(0);
  const [file, setFile] = useState<File | null>(null);
  const [link, setLink] = useState("");
  const [lyrics, setLyrics] = useState("");
  const [lang, setLang] = useState("");
  const [notes, setNotes] = useState("");
  const toggle = (id: number) => setPicked(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id]);
  const hasSong = Boolean(track || file || link.trim());
  const ready = title.trim() && picked.length > 0 && hasSong;
  const start = useMutation({
    mutationFn: async () => {
      let trackId: number | null = track || null;
      if (!trackId && file) trackId = (await audioTracksApi.upload(file, file.name.replace(/\.[^.]+$/, ""))).id;
      return releasesApi.fragMovie(projectId, {
        title: title.trim(),
        source_ids: picked,
        track_id: trackId,
        music_url: trackId ? "" : link.trim(),
        lyrics: lyrics.trim(),
        lang,
        notes: notes.trim(),
      });
    },
    onSuccess: (r) => {
      toast.success(r.started ? "Агент начал: хроника боёв, текст песни, две пробы" : "Переписка готова");
      qc.invalidateQueries({ queryKey: ["audio-tracks"] });
      navigate(r.to);
    },
    onError: (e) => toast.error(errText(e, "Мувик не запустился")),
  });
  if (videos.isLoading) return <Loading />;
  if (!list.length) {
    return <EmptyState icon="🎮" title="Нет записей игры" hint="Добавьте записи в проект карточкой «Ссылка или файл», потом возвращайтесь сюда." />;
  }
  return (
    <div className="series-col">
      <div className="series-row">
        <label className="field">
          <span>Название</span>
          <input className="input" value={title} maxLength={100} placeholder="Stay Together" onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="field">
          <span>Песня из музыки</span>
          <select className="input" value={track} onChange={(e) => setTrack(Number(e.target.value))}>
            <option value={0}>не из музыки</option>
            {(tracks.data ?? []).map((t) => (
              <option key={t.id} value={t.id}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {!track ? (
        <div className="series-row">
          <label className="field">
            <span>или файлом</span>
            <input className="input" type="file" accept="audio/*" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          <label className="field">
            <span>или ссылкой</span>
            <input className="input" value={link} disabled={Boolean(file)} placeholder="https://…" onChange={(e) => setLink(e.target.value)} />
          </label>
        </div>
      ) : null}
      <div className="li-cap">Записи игры: бои возьмутся из них, одна запись — подряд</div>
      <ul className="nv-top">
        {list.map((v) => (
          <li key={v.id}>
            <label className="aiv-check">
              <input type="checkbox" checked={picked.includes(v.id)} onChange={() => toggle(v.id)} />
              <span>{v.name}</span>
              <small className="muted">{formatDuration(v.duration_sec)}</small>
            </label>
          </li>
        ))}
      </ul>
      <label className="field">
        <span>Текст песни, по строке; [Припев] и пустые строки — не строки, «(x2)» — повтор. Нет — агент распознает сам</span>
        <textarea className="input" rows={6} value={lyrics} onChange={(e) => setLyrics(e.target.value)} />
      </label>
      <div className="series-row">
        <label className="field">
          <span>Язык песни</span>
          <select className="input" value={lang} onChange={(e) => setLang(e.target.value)}>
            {LYRIC_LANGS.map((l) => (
              <option key={l.value} value={l.value}>
                {l.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Пожелания агенту</span>
          <input className="input" value={notes} maxLength={600} placeholder="например, сначала клатч у R5" onChange={(e) => setNotes(e.target.value)} />
        </label>
      </div>
      <div className="series-row">
        <button className="btn primary sm" disabled={!ready || start.isPending} onClick={() => start.mutate()}>
          {start.isPending ? "Запускаю…" : `Начать мувик из ${picked.length || "…"} записей`}
        </button>
        <span className="muted">
          Откроется чат проекта: агент соберёт хронику боёв, выровняет текст песни и пришлёт две 20-секундные пробы. Части для TikTok по 58 с и подписи
          «ᴄʜᴀɴɴᴇʟ ⨯ ɢᴀᴍᴇ ⨯ трек · N/M» — из настроек проекта.
        </span>
      </div>
    </div>
  );
}

/* ---------- AMV ---------- */

const AMV_ASPECTS: { value: "9:16" | "16:9"; label: string }[] = [
  { value: "9:16", label: "9:16 (TikTok, Shorts)" },
  { value: "16:9", label: "16:9 (YouTube)" },
];

/**
 * Исходники проекта (фильм, серии, официальные трейлеры ОДНОГО тайтла) + песня (из музыки, файлом или ссылкой) + сюжет
 * по актам (по желанию) → работа AMV и переписка чата проекта с плейбуком amv и первым заданием (app/amv.py).
 */
function AmvForm({ projectId }: { projectId: number }) {
  const toast = useToast();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const videos = useQuery({ queryKey: navKeys.videos(projectId), queryFn: () => navApi.videos(projectId) });
  const tracks = useQuery({ queryKey: ["audio-tracks"], queryFn: audioTracksApi.list, staleTime: 60_000 });
  const list = useMemo(() => (videos.data?.videos ?? []).filter((v) => v.has_file), [videos.data]);
  const [picked, setPicked] = useState<number[]>([]);
  const [title, setTitle] = useState("");
  const [track, setTrack] = useState(0);
  const [file, setFile] = useState<File | null>(null);
  const [link, setLink] = useState("");
  const [notes, setNotes] = useState("");
  const [aspect, setAspect] = useState<"9:16" | "16:9">("9:16");
  const toggle = (id: number) => setPicked(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id]);
  const hasSong = Boolean(track || file || link.trim());
  const ready = title.trim() && picked.length > 0 && hasSong;
  const start = useMutation({
    mutationFn: async () => {
      let trackId: number | null = track || null;
      if (!trackId && file) trackId = (await audioTracksApi.upload(file, file.name.replace(/\.[^.]+$/, ""))).id;
      return releasesApi.amv(projectId, {
        title: title.trim(),
        source_ids: picked,
        track_id: trackId,
        music_url: trackId ? "" : link.trim(),
        notes: notes.trim(),
        aspect,
      });
    },
    onSuccess: (r) => {
      toast.success(r.started ? "Агент начал: структура песни, сцены, сюжет по актам, проба 20 с" : "Переписка готова");
      qc.invalidateQueries({ queryKey: ["audio-tracks"] });
      navigate(r.to);
    },
    onError: (e) => toast.error(errText(e, "AMV не запустился")),
  });
  if (videos.isLoading) return <Loading />;
  if (!list.length) {
    return <EmptyState icon="🎬" title="Нет видео для работы" hint="Добавьте в проект фильм, серии или официальные трейлеры карточкой «Ссылка или файл», потом возвращайтесь сюда." />;
  }
  return (
    <div className="series-col">
      <div className="series-row">
        <label className="field">
          <span>Название</span>
          <input className="input" value={title} maxLength={100} placeholder="Человек-бензопила · Pain" onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="field">
          <span>Песня из музыки</span>
          <select className="input" value={track} onChange={(e) => setTrack(Number(e.target.value))}>
            <option value={0}>не из музыки</option>
            {(tracks.data ?? []).map((t) => (
              <option key={t.id} value={t.id}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {!track ? (
        <div className="series-row">
          <label className="field">
            <span>или файлом</span>
            <input className="input" type="file" accept="audio/*" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          <label className="field">
            <span>или ссылкой</span>
            <input className="input" value={link} disabled={Boolean(file)} placeholder="https://…" onChange={(e) => setLink(e.target.value)} />
          </label>
        </div>
      ) : null}
      <div className="li-cap">Исходники: один тайтл — одна история. Только официальные: свой файл, официальные трейлеры и опенинги</div>
      <ul className="nv-top">
        {list.map((v) => (
          <li key={v.id}>
            <label className="aiv-check">
              <input type="checkbox" checked={picked.includes(v.id)} onChange={() => toggle(v.id)} />
              <span>{v.name}</span>
              <small className="muted">{formatDuration(v.duration_sec)}</small>
            </label>
          </li>
        ))}
      </ul>
      <label className="field">
        <span>Сюжет по актам (по желанию): знакомство → сближение → предательство → бой → финал. Нет — агент предложит сам</span>
        <textarea className="input" rows={4} value={notes} maxLength={1500} onChange={(e) => setNotes(e.target.value)} />
      </label>
      <div className="series-row">
        <label className="field">
          <span>Формат</span>
          <select className="input" value={aspect} onChange={(e) => setAspect(e.target.value as "9:16" | "16:9")}>
            {AMV_ASPECTS.map((a) => (
              <option key={a.value} value={a.value}>
                {a.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="series-row">
        <button className="btn primary sm" disabled={!ready || start.isPending} onClick={() => start.mutate()}>
          {start.isPending ? "Запускаю…" : `Начать AMV из ${picked.length || "…"} видео`}
        </button>
        <span className="muted">
          Откроется чат проекта: агент разберёт песню, соберёт сцены из видео проекта, предложит сюжет по частям песни и пришлёт 20-секундную пробу. Полная версия —
          после вашего «ок», она же попадёт в ленту.
        </span>
      </div>
    </div>
  );
}

/* ---------- Промо приложения ---------- */

type PromoScene = { asset_id: string; from: string; to: string; title: string };

function PromoForm({ projectId }: { projectId: number }) {
  const toast = useToast();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const assets = useQuery({ queryKey: ["promo-assets", projectId], queryFn: () => montageAssetsApi.listScoped({ projectId }) });
  const tracks = useQuery({ queryKey: ["audio-tracks"], queryFn: audioTracksApi.list, staleTime: 60_000 });
  const videos = useMemo(() => (assets.data ?? []).filter((a) => a.kind === "video"), [assets.data]);
  const [title, setTitle] = useState("");
  const [accent, setAccent] = useState("#ff6a1f");
  const [hook, setHook] = useState("");
  const [scenes, setScenes] = useState<PromoScene[]>([{ asset_id: "", from: "0", to: "6", title: "" }]);
  const [cta, setCta] = useState("");
  const [lines, setLines] = useState("");
  const [track, setTrack] = useState(0);
  const setScene = (index: number, patch: Partial<PromoScene>) => setScenes(scenes.map((s, i) => (i === index ? { ...s, ...patch } : s)));
  const ready = title.trim() && hook.trim() && cta.trim() && scenes.every((s) => s.asset_id && s.title.trim() && Number(s.to) > Number(s.from));
  const build = useMutation({
    mutationFn: () =>
      releasesApi.promo(projectId, {
        title: title.trim(),
        spec: {
          brand: { accent },
          hook: hook.split("\n").map((l) => l.trim()).filter(Boolean),
          scenes: scenes.map((s) => ({ asset_id: Number(s.asset_id), from: Number(s.from), to: Number(s.to), title: s.title.trim() })),
          end: { cta: cta.trim(), lines: lines.split("\n").map((l) => l.trim()).filter(Boolean) },
          music: track ? { track_id: track } : null,
        },
      }),
    onSuccess: (r) => {
      toast.success("Промо собрано: дальше правки и рендер на экране клипа");
      qc.invalidateQueries({ queryKey: navKeys.all });
      qc.invalidateQueries({ queryKey: releaseKeys.all });
      navigate(r.to);
    },
    onError: (e) => toast.error(errText(e, "Промо не собралось")),
  });
  if (assets.isLoading) return <Loading />;
  return (
    <div className="series-col">
      {!videos.length ? (
        <p className="aiv-warn">
          Нужны записи экрана: загрузите их в <Link to={projectPath(projectId, "files")}>файлы проекта</Link>, они появятся здесь.
        </p>
      ) : null}
      <div className="series-row">
        <label className="field">
          <span>Название</span>
          <input className="input" value={title} maxLength={100} onChange={(e) => setTitle(e.target.value)} placeholder="Приложение, промо" />
        </label>
        <label className="expl-color">
          <input type="color" value={accent} onChange={(e) => setAccent(e.target.value)} />
          <span className="muted">акцент</span>
        </label>
        <label className="field">
          <span>Музыка</span>
          <select className="input" value={track} onChange={(e) => setTrack(Number(e.target.value))}>
            <option value={0}>без музыки</option>
            {(tracks.data ?? []).map((t) => (
              <option key={t.id} value={t.id}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label className="field">
        <span>Первые слова, 1–3 строки по 1–3 слова</span>
        <textarea className="input" rows={3} value={hook} onChange={(e) => setHook(e.target.value)} placeholder={"Ищешь коллаб?\nХватит ждать.\nСвайпай."} />
      </label>
      <div className="li-cap">Сцены: запись экрана в телефоне и подпись над ним</div>
      {scenes.map((s, i) => (
        <div key={i} className="series-row nv-scene">
          <select className="input" value={s.asset_id} aria-label={`Запись сцены ${i + 1}`} onChange={(e) => setScene(i, { asset_id: e.target.value })}>
            <option value="">Запись…</option>
            {videos.map((a) => (
              <option key={a.id} value={a.id}>
                {a.label || a.original_filename || `Файл ${a.id}`}
              </option>
            ))}
          </select>
          <input className="input series-num" title="С какой секунды записи" aria-label="От, с" value={s.from} onChange={(e) => setScene(i, { from: e.target.value })} />
          <input className="input series-num" title="До какой секунды записи" aria-label="До, с" value={s.to} onChange={(e) => setScene(i, { to: e.target.value })} />
          <input className="input wide" placeholder="Подпись, 2–6 слов" value={s.title} onChange={(e) => setScene(i, { title: e.target.value })} />
          {scenes.length > 1 ? (
            <button className="btn ghost sm" title="Убрать сцену" onClick={() => setScenes(scenes.filter((_, n) => n !== i))}>
              ✕
            </button>
          ) : null}
        </div>
      ))}
      {scenes.length < 6 ? (
        <div>
          <button className="btn ghost sm" onClick={() => setScenes([...scenes, { asset_id: "", from: "0", to: "6", title: "" }])}>
            ＋ Сцена
          </button>
        </div>
      ) : null}
      <div className="series-row">
        <label className="field">
          <span>Финал: ссылка или призыв</span>
          <input className="input" value={cta} onChange={(e) => setCta(e.target.value)} placeholder="example.com" />
        </label>
        <label className="field">
          <span>Строки над ним, по одной</span>
          <textarea className="input" rows={2} value={lines} onChange={(e) => setLines(e.target.value)} />
        </label>
      </div>
      <div className="series-row">
        <button className="btn primary sm" disabled={!ready || build.isPending} onClick={() => build.mutate()}>
          {build.isPending ? "Собираю…" : "Собрать промо, 0 ₽"}
        </button>
        <span className="muted">Тонкую настройку и новые сборки делает агент в чате клипа: заменяются только слои промо, ваши слои остаются.</span>
      </div>
    </div>
  );
}

