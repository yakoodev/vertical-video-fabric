import { useEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import type { NavProject, NavState } from "@/api/nav";
import { Icon } from "@/components/Icon";
import { useModules } from "@/hooks/useModules";
import { projectPath } from "@/lib/paths";
import { useWorkspacePrefs } from "@/lib/workspacePrefs";

function projectIcon(p: NavProject): string {
  const name = p.name.toLowerCase();
  if (p.kind === "ai_video") return /истор/.test(name) ? "layers" : "playbox";
  if (p.kind === "series" || /сериал/.test(name)) return "film";
  if (p.kind === "promo" || /промо/.test(name)) return "mega";
  if (p.kind === "explainer" || /сов|истор/.test(name)) return "book";
  if (/apex|игр/.test(name)) return "pad";
  return "folder";
}

/** Знак FABRIC: в боковой панели и в шапке монтажа, где панели нет. Клик по нему — «Главная». */
export function BrandMark({ size = 24 }: { size?: number }) {
  const { uiV2 } = useWorkspacePrefs();
  if (uiV2) {
    return (
      <span
        className="side-brand-mark"
        style={{ width: size, height: size, fontSize: Math.max(11, Math.round(size * 0.54)) }}
        aria-hidden
      >
        F
      </span>
    );
  }
  return (
    <svg viewBox="0 0 24 24" aria-hidden width={size} height={size}>
      <path d="M4 7c0-2 1.6-3.5 3.5-3.5H21l-3 5H9L4 13z" fill="#a78bfa" />
      <path d="M4 16c0-2 1.6-3.5 3.5-3.5H17l-3 4.5H9l-5 4z" fill="#8b5cf6" />
    </svg>
  );
}

const shortName = (name: string) => name.replace(/\s*\(.*\)$/, "") || name;

const MAX_PROJECTS_MAIN = 5;

type ExtraNavItem = {
  key: string;
  to: string;
  icon: string;
  label: string;
  shortLabel: string;
  title: string;
  className: string;
  enabled: boolean;
  active: boolean;
};

/** Боковая панель: проекты со счётчиками, вне проектов, настройки и помощь внизу. */
export function Sidebar({
  nav,
  projectId,
  onCreateProject,
  onKeys,
}: {
  nav: NavState | undefined;
  projectId: number | null;
  onCreateProject: () => void;
  onKeys: () => void;
}) {
  const { on, data: modulesData } = useModules();
  const { uiV2, prefs, updatePrefs, toggleUiV2 } = useWorkspacePrefs();
  const { pathname } = useLocation();
  const inbox = nav?.inbox.total ?? 0;
  const isOn = (...heads: string[]) => heads.includes(pathname.split("/")[1] ?? "");
  const link = (active: boolean) => `side-link${active ? " on" : ""}`;
  const seriesOn = on("series");
  const ref = useRef<HTMLElement>(null);
  const projectCount = nav?.projects.length ?? 0;
  const [sheetTop, setSheetTop] = useState<number | null>(null);
  const projectsOn = projectId != null || isOn("projects");

  useEffect(() => {
    if (window.innerWidth > 760) return;
    const side = ref.current;
    const activeLink = side?.querySelector<HTMLElement>(".side-link.on");
    if (!activeLink || !side) return;
    const at = activeLink.getBoundingClientRect();
    const box = side.getBoundingClientRect();
    if (at.left >= box.left && at.right <= box.right) return;
    side.scrollLeft += at.left - box.left - (box.width - at.width) / 2;
  }, [pathname, projectId, projectCount]);

  useEffect(() => setSheetTop(null), [pathname]);

  useEffect(() => {
    if (sheetTop == null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSheetTop(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sheetTop]);

  const toggleSheet = () =>
    setSheetTop((open) => (open != null ? null : Math.max(8, (ref.current?.getBoundingClientRect().bottom ?? 0) + 4)));
  const pubsLabel = on("publishing") ? "Публикации и аккаунты" : "Готовые ролики";

  const moduleCounts = useMemo(() => {
    const list = modulesData?.modules ?? [];
    if (!list.length) return null;
    const active = list.filter((m) => m.enabled).length;
    return { active, total: list.length };
  }, [modulesData]);

  const visibleProjects = useMemo(() => {
    const all = nav?.projects ?? [];
    if (!uiV2 || prefs.menuMode === "all" || prefs.sidebarAllProjects || all.length <= MAX_PROJECTS_MAIN) {
      return all;
    }
    const top = all.slice(0, MAX_PROJECTS_MAIN);
    if (projectId != null && !top.some((p) => p.id === projectId)) {
      const cur = all.find((p) => p.id === projectId);
      if (cur) return [...top.slice(0, MAX_PROJECTS_MAIN - 1), cur];
    }
    return top;
  }, [nav?.projects, uiV2, prefs.menuMode, prefs.sidebarAllProjects, projectId]);

  const extraItems = useMemo<ExtraNavItem[]>(() => {
    const raw: ExtraNavItem[] = [
      {
        key: "pubs",
        to: "/pubs",
        icon: "users",
        label: pubsLabel,
        shortLabel: on("publishing") ? "Публикации" : "Готовое",
        title: on("publishing")
          ? "Публикации и аккаунты: что уже запощено, аккаунты площадок, готовые ролики"
          : "Готовые ролики",
        className: "side-k-pubs",
        enabled: true,
        active: isOn("pubs", "publications"),
      },
      {
        key: "files",
        to: "/files",
        icon: "file",
        label: "Общие файлы",
        shortLabel: "Файлы",
        title: "Общие файлы",
        className: "side-k-files",
        enabled: true,
        active: isOn("files"),
      },
      {
        key: "automation",
        to: "/automation",
        icon: "zap",
        label: "Авто",
        shortLabel: "Авто",
        title: "Автоматизация: автопилот и слежение за записями",
        className: "side-k-auto",
        enabled: on("autopilot") || on("vod_watch"),
        active: isOn("automation"),
      },
      {
        key: "help",
        to: "/help",
        icon: "help",
        label: "Помощь",
        shortLabel: "Помощь",
        title: "Помощь и инструкции",
        className: "side-k-help",
        enabled: true,
        active: isOn("help"),
      },
    ];
    const filtered = raw.filter((item) => !prefs.hiddenNav.includes(item.key));
    return [...filtered].sort((a, b) => Number(b.enabled) - Number(a.enabled));
  }, [pubsLabel, on, pathname, prefs.hiddenNav]);

  const hiddenProjectsCount = Math.max(0, (nav?.projects.length ?? 0) - visibleProjects.length);
  const isModulesPage = pathname === "/settings/modules";
  const isSettingsPage = isOn("settings") && !isModulesPage;
  const anyExtraActive = extraItems.some((item) => item.active);
  const moreOpen = prefs.sidebarMoreOpen || anyExtraActive;
  const disabledExtraCount = extraItems.filter((item) => !item.enabled).length;

  const projectSheet =
    sheetTop != null ? (
      <>
        <div className="side-sheet-back" onClick={() => setSheetTop(null)} />
        <div className="side-sheet" role="dialog" aria-label="Проекты" style={{ top: sheetTop }} onClick={() => setSheetTop(null)}>
          <NavLink to="/projects" end className={`side-sheet-item side-sheet-all${isOn("projects") ? " on" : ""}`}>
            <Icon name="folder" />
            <span className="side-t">Все проекты и видео</span>
          </NavLink>
          {(nav?.projects ?? []).map((p) => (
            <NavLink key={p.id} to={projectPath(p.id)} className={() => `side-sheet-item${p.id === projectId ? " on" : ""}`}>
              <Icon name={projectIcon(p)} />
              <span className="side-t">{shortName(p.name)}</span>
              {p.videos ? <span className="side-n">{p.videos}</span> : null}
            </NavLink>
          ))}
          <button
            type="button"
            className="side-sheet-item side-sheet-new"
            onClick={() => {
              setSheetTop(null);
              onCreateProject();
            }}
          >
            <Icon name="plus" />
            <span className="side-t">Новый проект</span>
          </button>
        </div>
      </>
    ) : null;

  /* ---------- Классическая боковая панель при ui_v2 = false ---------- */
  if (!uiV2) {
    return (
      <aside className="side" ref={ref}>
        <Link to="/" className="side-brand" title="На главную" aria-label="FABRIC — на главную">
          <BrandMark />
          <span>FABRIC</span>
        </Link>
        <NavLink to="/" end className={`${link(pathname === "/")} side-k-home`} title="Главная: что ждёт, что выйдет, что зашло">
          <Icon name="home" />
          <span className="side-t">Главная</span>
        </NavLink>
        {seriesOn ? (
          <button
            type="button"
            className={`${link(projectsOn)} side-k-projects`}
            onClick={toggleSheet}
            aria-expanded={sheetTop != null}
            aria-haspopup="dialog"
            title="Проекты: список, все проекты и новый проект"
          >
            <Icon name="folder" />
            <span className="side-t">
              Проекты<span className="side-caret" aria-hidden> ▾</span>
            </span>
          </button>
        ) : (
          <NavLink to="/projects" className={`${link(projectsOn)} side-k-projects`} title="Все проекты и видео">
            <Icon name="folder" />
            <span className="side-t">Проекты</span>
          </NavLink>
        )}
        <NavLink to="/projects" className={`side-head${isOn("projects") ? " on" : ""}`} title="Все проекты и видео">
          <Icon name="folder" />
          <span className="side-head-t">Проекты</span>
        </NavLink>
        {seriesOn
          ? (nav?.projects ?? []).map((p) => (
              <NavLink key={p.id} to={projectPath(p.id)} className={() => `${link(p.id === projectId)} side-proj`} title={p.name}>
                <Icon name={projectIcon(p)} />
                <span className="side-t">{shortName(p.name)}</span>
                {p.videos ? <span className="side-n">{p.videos}</span> : null}
              </NavLink>
            ))
          : null}
        {seriesOn ? (
          <button type="button" className="side-link side-proj" onClick={onCreateProject} title="Новый проект: канал, сериал или тема">
            <Icon name="plus" />
            <span className="side-t">Новый проект</span>
          </button>
        ) : null}
        <div className="side-sep" />
        <NavLink to="/inbox" className={`${link(isOn("inbox"))} side-k-inbox`} title="Одобрение, вопросы всех проектов, очередь задач">
          <Icon name="inbox" />
          <span className="side-t">Входящие</span>
          {inbox ? <span className="side-badge">{inbox}</span> : null}
        </NavLink>
        <NavLink to="/feed" className={`${link(isOn("feed"))} side-k-feed`} title="Лента: что сделали, но ещё не публиковали">
          <Icon name="feed" />
          <span className="side-t">Лента</span>
        </NavLink>
        <NavLink
          to="/pubs"
          className={`${link(isOn("pubs"))} side-k-pubs`}
          title={on("publishing") ? "Публикации и аккаунты: что уже запощено, аккаунты площадок, готовые ролики" : "Готовые ролики"}
        >
          <Icon name="users" />
          <span className="side-t side-t-long">{pubsLabel}</span>
          <span className="side-t side-t-short">{on("publishing") ? "Публикации" : "Готовое"}</span>
        </NavLink>
        <NavLink to="/files" className={`${link(isOn("files"))} side-k-files`} title="Общие файлы">
          <Icon name="file" />
          <span className="side-t side-t-long">Общие файлы</span>
          <span className="side-t side-t-short">Файлы</span>
        </NavLink>
        <div className="side-sp" />
        <NavLink to="/settings" className={`${link(isOn("settings"))} side-k-settings`} title="Настройки">
          <Icon name="settings" />
          <span className="side-t">Настройки</span>
        </NavLink>
        <NavLink to="/help" className={`${link(isOn("help"))} side-k-help`} title="Помощь">
          <Icon name="help" />
          <span className="side-t">Помощь</span>
        </NavLink>
        <button
          type="button"
          className="side-link side-k-v2"
          onClick={() => toggleUiV2(true)}
          title="Включить новый интерфейс FABRIC 2.0 (вернуться можно в любой момент через «Вид»)"
        >
          <Icon name="layers" />
          <span className="side-t side-t-long">Новый интерфейс</span>
          <span className="side-t side-t-short">FABRIC 2</span>
        </button>
        <div className="side-mini">
          <button type="button" onClick={onKeys} title="Горячие клавиши (?)">
            <Icon name="keyboard" size={15} />
            <span>Клавиши</span>
          </button>
          <form action="/logout" method="post">
            <button type="submit" title="Выйти">
              <Icon name="logout" size={15} />
              <span>Выйти</span>
            </button>
          </form>
        </div>
        {projectSheet}
      </aside>
    );
  }

  /* ---------- FABRIC 2.0: адаптивная панель «Главное | Всё» + «Возможности» + «Ещё» ---------- */
  const renderExtraLink = (item: ExtraNavItem) => (
    <NavLink
      key={item.key}
      to={item.to}
      className={`${link(item.active)} ${item.className}${item.enabled ? "" : " is-off"}`}
      title={item.enabled ? item.title : `${item.title} (выключено — откройте, чтобы включить)`}
    >
      <Icon name={item.icon} size={17} />
      <span className="side-t side-t-long">{item.label}</span>
      <span className="side-t side-t-short">{item.shortLabel}</span>
      {!item.enabled ? <span className="side-off-tag">выкл</span> : null}
    </NavLink>
  );

  return (
    <aside className="side" ref={ref}>
      <Link to="/" className="side-brand" title="На главную" aria-label="FABRIC — на главную">
        <BrandMark size={24} />
        <span>FABRIC</span>
      </Link>

      <NavLink to="/" end className={`${link(pathname === "/")} side-k-home`} title="Главная: шаги, что ждёт и что зашло">
        <Icon name="home" size={17} />
        <span className="side-t">Главная</span>
      </NavLink>

      {seriesOn ? (
        <button
          type="button"
          className={`${link(projectsOn)} side-k-projects`}
          onClick={toggleSheet}
          aria-expanded={sheetTop != null}
          aria-haspopup="dialog"
          title="Проекты: список, все проекты и новый проект"
        >
          <Icon name="folder" size={17} />
          <span className="side-t">
            Проекты<span className="side-caret" aria-hidden> ▾</span>
          </span>
        </button>
      ) : (
        <NavLink to="/projects" className={`${link(projectsOn)} side-k-projects`} title="Все проекты и видео">
          <Icon name="folder" size={17} />
          <span className="side-t">Проекты</span>
        </NavLink>
      )}

      <NavLink to="/projects" className={`side-head${isOn("projects") ? " on" : ""}`} title="Все проекты и видео">
        <Icon name="folder" size={17} />
        <span className="side-head-t">Проекты</span>
      </NavLink>

      {seriesOn
        ? visibleProjects.map((p) => (
            <NavLink key={p.id} to={projectPath(p.id)} className={() => `${link(p.id === projectId)} side-proj`} title={p.name}>
              <Icon name={projectIcon(p)} size={16} />
              <span className="side-t">{shortName(p.name)}</span>
              {p.videos ? <span className="side-n">{p.videos}</span> : null}
            </NavLink>
          ))
        : null}

      {seriesOn && prefs.menuMode === "main" && (hiddenProjectsCount > 0 || prefs.sidebarAllProjects) && (nav?.projects.length ?? 0) > MAX_PROJECTS_MAIN ? (
        <button
          type="button"
          className="side-link side-proj side-projects-more"
          onClick={() => updatePrefs({ sidebarAllProjects: !prefs.sidebarAllProjects })}
        >
          <span className="side-t">
            {prefs.sidebarAllProjects ? "Свернуть список" : `Ещё ${hiddenProjectsCount} проектов`}
          </span>
        </button>
      ) : null}

      {seriesOn ? (
        <button type="button" className="side-link side-proj" onClick={onCreateProject} title="Новый проект: канал, сериал или тема">
          <Icon name="plus" size={16} />
          <span className="side-t">Новый проект</span>
        </button>
      ) : null}

      <div className="side-sep" />

      {!prefs.hiddenNav.includes("inbox") ? (
        <NavLink to="/inbox" className={`${link(isOn("inbox"))} side-k-inbox`} title="Одобрение, вопросы всех проектов, очередь задач">
          <Icon name="inbox" size={17} />
          <span className="side-t">Входящие</span>
          {inbox ? <span className="side-badge">{inbox}</span> : null}
        </NavLink>
      ) : null}

      {!prefs.hiddenNav.includes("feed") ? (
        <NavLink to="/feed" className={`${link(isOn("feed"))} side-k-feed`} title="Лента: готовые ролики до публикации">
          <Icon name="feed" size={17} />
          <span className="side-t">Лента</span>
        </NavLink>
      ) : null}

      <NavLink
        to="/settings/modules"
        className={`${link(isModulesPage)} side-k-caps`}
        title="Возможности: включение и выключение функций комбайна"
      >
        <Icon name="layers" size={17} />
        <span className="side-t">Возможности</span>
        {moduleCounts ? (
          <span className="side-cap-count">
            {moduleCounts.active}/{moduleCounts.total}
          </span>
        ) : null}
      </NavLink>

      {prefs.menuMode === "all" ? (
        extraItems.map(renderExtraLink)
      ) : extraItems.length > 0 ? (
        <>
          <button
            type="button"
            className="side-link side-more-toggle"
            aria-expanded={moreOpen}
            onClick={() => updatePrefs({ sidebarMoreOpen: !moreOpen })}
          >
            <Icon name="down" size={15} className="side-more-chev" />
            <span className="side-t">
              Ещё ({extraItems.length}
              {disabledExtraCount ? ` · ${disabledExtraCount} выкл` : ""})
            </span>
          </button>
          <div className={`side-more-group${moreOpen ? "" : " is-closed"}`}>{extraItems.map(renderExtraLink)}</div>
        </>
      ) : null}

      <div className="side-sp" />

      <NavLink to="/settings" className={`${link(isSettingsPage)} side-k-settings`} title="Настройки сервиса">
        <Icon name="settings" size={17} />
        <span className="side-t">Настройки</span>
      </NavLink>

      <div className="side-mode-seg" role="group" aria-label="Полнота бокового меню">
        <button
          type="button"
          className={`side-mode-btn${prefs.menuMode === "main" ? " on" : ""}`}
          onClick={() => updatePrefs({ menuMode: "main" })}
        >
          Главное
        </button>
        <button
          type="button"
          className={`side-mode-btn${prefs.menuMode === "all" ? " on" : ""}`}
          onClick={() => updatePrefs({ menuMode: "all" })}
        >
          Всё
        </button>
      </div>

      <div className="side-mini">
        <button type="button" onClick={onKeys} title="Горячие клавиши (?)">
          <Icon name="keyboard" size={15} />
          <span>Клавиши</span>
        </button>
        <form action="/logout" method="post">
          <button type="submit" title="Выйти">
            <Icon name="logout" size={15} />
            <span>Выйти</span>
          </button>
        </form>
      </div>

      {projectSheet}
    </aside>
  );
}
