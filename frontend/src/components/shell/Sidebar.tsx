import { useEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import type { NavProject, NavState } from "@/api/nav";
import { Icon } from "@/components/Icon";
import { useModules } from "@/hooks/useModules";
import { useCurrentUser } from "@/hooks/useCurrentUser";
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
  onOpenView,
}: {
  nav: NavState | undefined;
  projectId: number | null;
  onCreateProject: () => void;
  onKeys: () => void;
  onOpenView?: () => void;
}) {
  const { on, data: modulesData } = useModules();
  const { user: me } = useCurrentUser();
  const { uiV2, prefs, updatePrefs, toggleUiV2 } = useWorkspacePrefs();
  const { pathname } = useLocation();
  const inbox = nav?.inbox.total ?? 0;
  const isOn = (...heads: string[]) => heads.includes(pathname.split("/")[1] ?? "");
  const link = (active: boolean) => `side-link${active ? " on" : ""}`;
  const seriesOn = on("series");
  const ref = useRef<HTMLElement>(null);
  const projectCount = nav?.projects.length ?? 0;
  const [sheetTop, setSheetTop] = useState<number | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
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

  useEffect(() => {
    setSheetTop(null);
    setMobileMenuOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (sheetTop == null && !mobileMenuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setSheetTop(null);
        setMobileMenuOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sheetTop, mobileMenuOpen]);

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
    const score = (p: NavProject) => {
      if (p.id === projectId) return 3;
      if (prefs.preset === "creator" && ["ai_video", "explainer", "story", "stories"].includes(p.kind ?? "")) return 2;
      if (prefs.preset === "studio3d" && ["series3d", "ai_video", "explainer"].includes(p.kind ?? "")) return 2;
      if (prefs.preset === "streamer" && (!p.kind || ["stream", "series", "gaming"].includes(p.kind))) return 2;
      return 1;
    };
    const ordered = [...all].sort((a, b) => score(b) - score(a));
    return ordered.slice(0, MAX_PROJECTS_MAIN);
  }, [nav?.projects, uiV2, prefs.menuMode, prefs.sidebarAllProjects, prefs.preset, projectId]);

  const extraItems = useMemo<ExtraNavItem[]>(() => {
    const raw: ExtraNavItem[] = [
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
  }, [on, pathname, prefs.hiddenNav]);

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
        {me ? (
        <div
          className="side-user-pill"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 6,
            padding: "6px 10px",
            margin: "2px 0 4px",
            borderRadius: 8,
            border: "1px solid var(--border)",
            background: "var(--surface-2, rgba(255,255,255,0.03))",
            fontSize: 12,
          }}
        >
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={`${me.display_name} (@${me.username}) · ${me.role_label}`}>
            <b>{me.display_name}</b>
            <span className="muted"> · {me.role_label}</span>
          </span>
          {me.is_admin ? (
            <NavLink to="/settings/users" className="muted" style={{ fontSize: 11, whiteSpace: "nowrap" }} title="Управление пользователями">
              люди
            </NavLink>
          ) : null}
        </div>
      ) : null}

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
    <>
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
        <NavLink to="/feed" className={`${link(isOn("feed"))} side-k-feed`} title="Лента: готовые ролики на проверке и к публикации">
          <Icon name="feed" size={17} />
          <span className="side-t">Лента</span>
        </NavLink>
      ) : null}

      {!prefs.hiddenNav.includes("pubs") ? (
        <NavLink
          to="/pubs"
          className={`${link(isOn("pubs", "publications"))} side-k-pubs`}
          title={
            on("publishing")
              ? "Публикации и аккаунты: подключённые каналы, прокси, расписание и готовые ролики"
              : "Готовые ролики"
          }
        >
          <Icon name="users" size={17} />
          <span className="side-t side-t-long">{pubsLabel}</span>
          <span className="side-t side-t-short">{on("publishing") ? "Публикации" : "Готовое"}</span>
        </NavLink>
      ) : null}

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

      <NavLink to="/settings" className={`${link(isSettingsPage)} side-k-settings`} title="Настройки сервиса, прокси и оформление">
        <Icon name="settings" size={17} />
        <span className="side-t">Настройки</span>
      </NavLink>

      <NavLink
        to="/settings/modules"
        className={`${link(isModulesPage)} side-k-caps`}
        title="Модули и движки: включение и выключение тяжёлых функций сервиса"
      >
        <Icon name="layers" size={17} />
        <span className="side-t">Модули</span>
        {moduleCounts ? (
          <span className="side-cap-count">
            {moduleCounts.active}/{moduleCounts.total}
          </span>
        ) : null}
      </NavLink>

      <button
        type="button"
        className={`${link(mobileMenuOpen || isSettingsPage || isModulesPage || isOn("inbox", "files", "automation", "help"))} side-k-mobile-menu`}
        aria-expanded={mobileMenuOpen}
        aria-haspopup="dialog"
        onClick={() => {
          setSheetTop(null);
          setMobileMenuOpen((v) => !v);
        }}
        title="Все разделы и настройки"
      >
        <Icon name="menu" size={17} />
        <span className="side-t">Меню</span>
        {inbox ? <span className="side-badge">{inbox}</span> : null}
      </button>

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

    </aside>
      {projectSheet}
      {mobileMenuOpen ? (
        <>
          <div className="side-sheet-back" onClick={() => setMobileMenuOpen(false)} />
          <div className="side-mobile-drawer" role="dialog" aria-label="Меню разделов" onClick={(e) => e.stopPropagation()}>
            <div className="side-mobile-drawer-head">
              <strong>Меню FABRIC</strong>
              <button type="button" className="pub-x" aria-label="Закрыть меню" onClick={() => setMobileMenuOpen(false)}>
                ×
              </button>
            </div>
            <div className="side-mobile-drawer-list">
              <NavLink to="/inbox" className={`side-sheet-item${isOn("inbox") ? " on" : ""}`} onClick={() => setMobileMenuOpen(false)}>
                <Icon name="inbox" />
                <span className="side-t">Входящие (запросы ИИ и задачи)</span>
                {inbox ? <span className="side-n">{inbox}</span> : null}
              </NavLink>
              <NavLink to="/pubs?tab=accounts" className={`side-sheet-item${isOn("pubs") ? " on" : ""}`} onClick={() => setMobileMenuOpen(false)}>
                <Icon name="users" />
                <span className="side-t">Аккаунты YouTube / TikTok и прокси</span>
              </NavLink>
              <NavLink to="/settings" className={`side-sheet-item${isSettingsPage ? " on" : ""}`} onClick={() => setMobileMenuOpen(false)}>
                <Icon name="settings" />
                <span className="side-t">Настройки (прокси, тема, рендер)</span>
              </NavLink>
              <NavLink to="/settings/modules" className={`side-sheet-item${isModulesPage ? " on" : ""}`} onClick={() => setMobileMenuOpen(false)}>
                <Icon name="layers" />
                <span className="side-t">Модули и движки</span>
                {moduleCounts ? <span className="side-n">{moduleCounts.active}/{moduleCounts.total}</span> : null}
              </NavLink>
              <NavLink to="/files" className={`side-sheet-item${isOn("files") ? " on" : ""}`} onClick={() => setMobileMenuOpen(false)}>
                <Icon name="file" />
                <span className="side-t">Общие файлы</span>
              </NavLink>
              <NavLink to="/automation" className={`side-sheet-item${isOn("automation") ? " on" : ""}`} onClick={() => setMobileMenuOpen(false)}>
                <Icon name="zap" />
                <span className="side-t">Автоматизация</span>
              </NavLink>
              <NavLink to="/help" className={`side-sheet-item${isOn("help") ? " on" : ""}`} onClick={() => setMobileMenuOpen(false)}>
                <Icon name="help" />
                <span className="side-t">Помощь</span>
              </NavLink>
              {onOpenView ? (
                <button
                  type="button"
                  className="side-sheet-item"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    onOpenView();
                  }}
                >
                  <Icon name="sliders" />
                  <span className="side-t">Вид и акцентный цвет</span>
                </button>
              ) : null}
              <form action="/logout" method="post" style={{ marginTop: 4 }}>
                <button type="submit" className="side-sheet-item" style={{ color: "var(--text-dim)" }}>
                  <Icon name="logout" />
                  <span className="side-t">Выйти</span>
                </button>
              </form>
            </div>
          </div>
        </>
      ) : null}
    </>
  );
}
