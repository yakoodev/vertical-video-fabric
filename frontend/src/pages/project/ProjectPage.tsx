import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, useLocation, useParams, useSearchParams } from "react-router-dom";
import { navApi, navKeys } from "@/api/nav";
import { Icon } from "@/components/Icon";
import { PageTabs, type PageTab } from "@/components/PageTabs";
import { useShell } from "@/components/AppShell";
import { lazyPage } from "@/lazyPage";
import { projectPath } from "@/lib/paths";
import { LORE_TABS, movedProjectTab, projectTabs } from "@/lib/tabs";
import { useWorkspacePrefs } from "@/lib/workspacePrefs";
import { projectsApi } from "@/api/projects";
import { referenceKeys, referencesApi } from "@/api/references";
import { qk } from "@/api/keys";
import { ErrorState, Loading, plural } from "@/components/ui";
import { AutopilotTab } from "@/pages/project/AutopilotTab";
import { useModules } from "@/hooks/useModules";
import { ProjectBriefTab } from "@/pages/project/ProjectBriefTab";
import { ProjectChatTab } from "@/pages/project/ProjectChatTab";
import { ProjectHypothesesTab } from "@/pages/project/ProjectHypothesesTab";
import { KnowledgeCard, KnowledgeTab } from "@/pages/project/ProjectKnowledge";
import { ProjectRulesTab } from "@/pages/project/ProjectRulesTab";
import { ProjectStatsTab } from "@/pages/project/ProjectStatsTab";

/**
 * Страница проекта /p/:projectId (app/projects.py): всё про канал или тему. Вкладка в адресе (?tab=);
 * старые значения ?tab= с /series/:id работают как были. Лор, правила и гипотезы — одна вкладка.
 */

type Tab =
  | "videos"
  | "clips"
  | "questions"
  | "files"
  | "refs"
  | "chat"
  | "know"
  | "brief"
  | "rules"
  | "hyp"
  | "stats"
  | "autopilot"
  | "materials"
  | "models3d";
const TAB_ALIAS: Record<string, Tab> = { lore: "know", auto: "autopilot" };

const ProjectVideosTab = lazyPage<{ projectId: number; onNewVideo: () => void }>(
  () => import("@/pages/project/ProjectVideosTab"),
  "ProjectVideosTab",
);
const ProjectClips = lazyPage<{ projectId: number }>(() => import("@/components/ClipGrid"), "ProjectClipsTab");
const ProjectQuestions = lazyPage<{ projectId: number }>(() => import("@/pages/workspace/AllStreamQuestions"), "AllStreamQuestions");
const ProjectFiles = lazyPage<{ projectId: number }>(() => import("@/pages/MontageAssetsPage"), "MontageAssetsPage");
const ProjectMaterials = lazyPage<{ projectId: number }>(() => import("@/pages/project/ProjectMaterials"), "ProjectMaterials");
const ProjectModels3d = lazyPage<{ projectId: number }>(() => import("@/pages/models3d/Models3dTab"), "Models3dTab");
const ProjectReferences = lazyPage<{ projectId: number }>(
  () => import("@/pages/project/ProjectReferencesTab"),
  "ProjectReferencesTab",
);

/** FABRIC 2.0: 5 закреплённых вкладок + «Ещё ▾» с закрепить/убрать, с сохранением .ptabs [data-tab] для цифр 1–9. */
function ProjectTabsV2({
  allTabs,
  active,
  projectKind,
  onOpenView,
}: {
  allTabs: PageTab[];
  active: string;
  projectKind?: string;
  onOpenView: () => void;
}) {
  const { prefs, updatePrefs } = useWorkspacePrefs();
  const [moreOpen, setMoreOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!moreOpen) return;
    const onClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setMoreOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMoreOpen(false);
    };
    window.addEventListener("click", onClick);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("click", onClick);
      window.removeEventListener("keydown", onKey);
    };
  }, [moreOpen]);

  const { pinned, overflow } = useMemo(() => {
    const contextHidden = new Set<string>();
    if (projectKind && ["ai_video", "stories", "explainer", "promo"].includes(projectKind)) {
      contextHidden.add("models3d");
    }
    if (prefs.menuMode === "all" || allTabs.length <= 6) {
      return { pinned: allTabs, overflow: [] as PageTab[] };
    }
    const pinSet = new Set(["videos", ...prefs.pinnedProjectTabs.filter((k) => !contextHidden.has(k))]);
    const main = allTabs.filter((t) => pinSet.has(t.key) || t.key === active);
    const rest = allTabs.filter((t) => !main.some((m) => m.key === t.key));
    return { pinned: main, overflow: rest };
  }, [allTabs, prefs.menuMode, prefs.pinnedProjectTabs, active, projectKind]);

  const togglePin = (key: string) => {
    if (key === "videos") return;
    updatePrefs((prev) => {
      const exists = prev.pinnedProjectTabs.includes(key);
      const next = exists
        ? prev.pinnedProjectTabs.filter((k) => k !== key)
        : [...prev.pinnedProjectTabs, key];
      return { ...prev, preset: "custom", pinnedProjectTabs: next };
    });
  };

  return (
    <div className="ptabs-v2-wrap" ref={wrapRef}>
      <div className="ptabs-v2-bar">
        <nav className="ptabs ptabs-v2" aria-label="Вкладки проекта">
          {pinned.map((t) => (
            <Link
              key={t.key}
              to={t.to}
              replace
              data-tab={t.key}
              className={t.key === active ? "on" : ""}
              aria-current={t.key === active ? "page" : undefined}
            >
              {t.label}
              {t.count != null ? <span className="ptabs-n">{t.count}</span> : null}
            </Link>
          ))}
        </nav>
        {overflow.length > 0 ? (
          <button
            type="button"
            className={`ptabs-more-btn${moreOpen ? " on" : ""}`}
            aria-expanded={moreOpen}
            aria-haspopup="menu"
            onClick={(e) => {
              e.stopPropagation();
              setMoreOpen((v) => !v);
            }}
          >
            <span>Ещё ({overflow.length})</span>
            <Icon name="down" size={14} />
          </button>
        ) : null}
      </div>
      {moreOpen && overflow.length > 0 ? (
        <div className="ptabs-more-pop" role="menu" onClick={(e) => e.stopPropagation()}>
          <div className="ptabs-more-head">
            <span>Остальные вкладки</span>
            <button
              type="button"
              className="view-link-btn"
              onClick={() => {
                setMoreOpen(false);
                onOpenView();
              }}
            >
              Настроить
            </button>
          </div>
          {overflow.map((t) => {
            const isPinned = prefs.pinnedProjectTabs.includes(t.key);
            return (
              <div key={t.key} className="ptabs-more-item">
                <Link
                  to={t.to}
                  replace
                  role="menuitem"
                  className={`ptabs-more-link${t.key === active ? " on" : ""}`}
                  onClick={() => setMoreOpen(false)}
                >
                  <span>{t.label}</span>
                  {t.count != null ? <span className="ptabs-n">{t.count}</span> : null}
                </Link>
                <button
                  type="button"
                  className={`ptabs-pin-btn${isPinned ? " on" : ""}`}
                  title={isPinned ? "Открепить" : "Закрепить в панели вкладок"}
                  onClick={() => togglePin(t.key)}
                >
                  {isPinned ? "Убрать" : "Закрепить"}
                </button>
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

export function ProjectPage() {
  const { projectId } = useParams();
  const id = Number(projectId);
  // Вкладка — в адресе (?tab=expl): перезагрузка и ссылка открывают то же место.
  const [params, setParams] = useSearchParams();
  const { hash } = useLocation();
  const asked = params.get("tab");
  const moved = movedProjectTab(asked, params.get("sub"));
  const tab = (asked && (TAB_ALIAS[asked] ?? asked)) as Tab | null;
  const setTab = (next: Tab) =>
    setParams(
      (prev) => {
        const p = new URLSearchParams(prev);
        p.set("tab", next);
        p.delete("sub");
        return p;
      },
      { replace: true },
    );
  const project = useQuery({ queryKey: qk.channelProject(id), queryFn: () => projectsApi.get(id), enabled: id > 0 });
  const nav = useQuery({ queryKey: navKeys.all, queryFn: navApi.get, staleTime: 15_000 });
  // Число референсов для кнопки в шапке (тот же запрос, что у вкладки: открыть её — без второго запроса).
  const refs = useQuery({
    queryKey: referenceKeys.list(id),
    queryFn: () => referencesApi.list(id),
    enabled: id > 0,
    staleTime: 30_000,
  });
  const { openNewVideo, openViewSettings } = useShell();
  const { on } = useModules();
  const { uiV2 } = useWorkspacePrefs();
  const tabs = projectTabs(on);
  const lore = tab === "brief" || tab === "rules" || tab === "hyp";
  const shown: Tab = lore || (tab && tabs.some((t) => t.key === tab)) ? (tab as Tab) : "videos";
  const navProject = nav.data?.projects.find((x) => x.id === id);

  // Старые вкладки ?tab=expl и другие: остальные параметры и якорь едут с собой, ссылки из Telegram не ломаются.
  if (moved) {
    const next = new URLSearchParams(params);
    next.delete("tab");
    if (asked !== "aiv" || !params.get("sub")) next.delete("sub");
    for (const [key, value] of Object.entries(moved)) next.set(key, value);
    return <Navigate to={`${projectPath(id)}?${next.toString()}${hash}`} replace />;
  }
  if (project.isLoading) return <Loading />;
  if (project.isError || !project.data) return <ErrorState error={project.error} onRetry={() => project.refetch()} />;
  const p = project.data;

  const videosCount = navProject?.videos ?? p.sources?.length ?? 0;
  const readyCount = (p.sources ?? []).reduce((sum, s) => sum + (s.clips_count ?? 0), 0);
  const inLore = shown === "know" || shown === "brief" || shown === "rules" || shown === "hyp";
  const tabItems: PageTab[] = tabs.map(({ key, label }) => ({
    key,
    label,
    to: projectPath(id, key),
    count: key === "questions" && navProject?.open_questions ? navProject.open_questions : null,
  }));

  return (
    <>
      <div className="page-title page-title-row">
        <div className="page-title-main">
          <h1>{p.name}</h1>
          <div className="page-sub">
            {navProject?.releases
              ? `${navProject.sources ? `${plural(navProject.sources, "видео", "видео", "видео")} и ` : ""}${plural(navProject.releases, "выпуск", "выпуска", "выпусков")}`
              : plural(videosCount, "видео", "видео", "видео")}
            {readyCount ? ` · ${plural(readyCount, "готовый файл", "готовых файла", "готовых файлов")}` : ""}
            {p.description ? `. ${p.description}` : ""}
            {p.brand ? ` · бренд «${p.brand.name}»` : ""}
          </div>
        </div>
        <div className="page-title-acts">
          {!uiV2 ? (
            <Link
              className={`btn btn-xl proj-refs-btn${shown === "refs" ? " is-on" : ""}`}
              to={projectPath(id, "refs")}
              title="Референсы: примеры стиля — что взять и разбор"
              aria-label="Референсы проекта"
            >
              <Icon name="star" />
              <span className="proj-refs-label">Референсы</span>
              {refs.data?.counts.total ? (
                <span className={`proj-refs-n${refs.data.counts.pinned ? " is-pinned" : ""}`}>
                  {refs.data.counts.pinned ? `★${refs.data.counts.pinned} · ` : ""}
                  {refs.data.counts.total}
                </span>
              ) : null}
            </Link>
          ) : null}
          <button className="btn primary btn-xl" onClick={openNewVideo} title="Ссылка, файл или ролик с нуля: выбрать тип (N)">
            <Icon name="plus" />
            Новое видео
          </button>
        </div>
      </div>
      {uiV2 ? (
        <ProjectTabsV2 allTabs={tabItems} active={inLore ? "know" : shown} projectKind={p.kind} onOpenView={openViewSettings} />
      ) : (
        <PageTabs label="Вкладки проекта" active={inLore ? "know" : shown} tabs={tabItems} />
      )}
      <div className="series-body">
        {inLore ? (
          <nav className="pills" aria-label="Лор и правила">
            {LORE_TABS.map(({ key, label }) => (
              <button key={key} className={`pill${shown === key ? " on" : ""}`} onClick={() => setTab(key)}>
                {label}
              </button>
            ))}
          </nav>
        ) : null}
        <Suspense fallback={<Loading />}>
          {shown === "videos" ? (
            <div className="proj-split">
              <div className="proj-split-main">
                <ProjectVideosTab projectId={id} onNewVideo={openNewVideo} />
              </div>
              <KnowledgeCard projectId={id} />
            </div>
          ) : null}
          {shown === "clips" ? <ProjectClips projectId={id} /> : null}
          {shown === "questions" ? <ProjectQuestions projectId={id} /> : null}
          {shown === "files" ? <ProjectFiles projectId={id} /> : null}
          {shown === "refs" ? <ProjectReferences projectId={id} /> : null}
          {shown === "materials" ? <ProjectMaterials projectId={id} /> : null}
          {shown === "models3d" ? <ProjectModels3d projectId={id} /> : null}
        </Suspense>
        {shown === "know" ? <KnowledgeTab projectId={id} /> : null}
        {shown === "brief" ? <ProjectBriefTab project={p} /> : null}
        {shown === "rules" ? <ProjectRulesTab projectId={id} /> : null}
        {shown === "stats" ? <ProjectStatsTab projectId={id} /> : null}
        {shown === "hyp" ? <ProjectHypothesesTab projectId={id} /> : null}
        {shown === "autopilot" ? (
          <>
            {on("automation") ? (
              <p className="inbox-line">
                Разовый запуск по одной ссылке без настройки автопилота: <Link to={`/automation?project=${id}`}>Авто →</Link>
              </p>
            ) : null}
            <AutopilotTab projectId={id} />
          </>
        ) : null}
        {shown === "chat" ? <ProjectChatTab projectId={id} /> : null}
      </div>
    </>
  );
}
