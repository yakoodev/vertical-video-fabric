import { useMemo, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { Icon } from "@/components/Icon";
import { useActiveInView } from "@/components/PageTabs";
import { PageHead } from "@/components/ui";
import { RenderPresetsSettings, BannersSettings, AudioSettings, SubtitlesSettings } from "@/pages/settings/AssetSettings";
import { PromptsSettings } from "@/pages/settings/PromptsSettings";
import { DefaultsSettings } from "@/pages/settings/DefaultsSettings";
import { BackupSettings } from "@/pages/settings/BackupSettings";
import { ProxySettings } from "@/pages/settings/ProxySettings";
import { BrandsSettings } from "@/pages/settings/BrandsSettings";
import { TelegramSettings } from "@/pages/settings/TelegramSettings";
import { ModulesSettings } from "@/pages/settings/ModulesSettings";
import { UsageSettings } from "@/pages/settings/UsageSettings";
import { UsersSettings } from "@/pages/settings/UsersSettings";
import { useCurrentUser } from "@/hooks/useCurrentUser";
import { HotkeysSettings } from "@/pages/settings/HotkeysSettings";
import { VoiceEditSettingsPage } from "@/pages/settings/VoiceEditSettings";
import { useModules } from "@/hooks/useModules";
import { SECTIONS, visibleTabs } from "@/lib/tabs";
import { ACCENT_PRESETS, resolveAccent, useWorkspacePrefs } from "@/lib/workspacePrefs";

const SETTINGS_GROUPS: readonly { id: string; title: string; keys: readonly string[] }[] = [
  { id: "look", title: "Оформление", keys: ["render", "banners", "audio", "subtitles", "brands"] },
  { id: "ai", title: "Возможности и ИИ", keys: ["modules", "defaults", "prompts", "voice", "usage"] },
  { id: "sys", title: "Система и связи", keys: ["users", "proxy", "telegram", "hotkeys", "backup"] },
];

const MAIN_SETTINGS_KEYS = new Set(["render", "subtitles", "brands", "modules", "defaults", "usage", "proxy", "users"]);

export function SettingsPage() {
  const { on } = useModules();
  const { isAdmin } = useCurrentUser();
  const { uiV2, prefs, updatePrefs, toggleUiV2 } = useWorkspacePrefs();
  const telegramOn = on("telegram");
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const railRef = useActiveInView<HTMLElement>(".settings-tab.active", pathname);
  const [search, setSearch] = useState("");
  const [showAll, setShowAll] = useState(false);

  const allTabs = useMemo(() => visibleTabs(SECTIONS.settings.tabs, on).filter((t) => isAdmin || (t.key !== "users" && t.key !== "backup")), [on, isAdmin]);
  const activeKey = pathname.split("/")[2] ?? "render";
  const needle = search.trim().toLowerCase();

  const grouped = useMemo(() => {
    const useCompact = uiV2 && prefs.menuMode === "main" && !showAll && !needle;
    const filtered = allTabs.filter((t) => {
      if (needle && !t.label.toLowerCase().includes(needle) && !t.key.toLowerCase().includes(needle)) return false;
      if (useCompact && !MAIN_SETTINGS_KEYS.has(t.key) && t.key !== activeKey) return false;
      return true;
    });
    const used = new Set<string>();
    const out = SETTINGS_GROUPS.map((g) => {
      const items = g.keys
        .map((k) => filtered.find((t) => t.key === k))
        .filter((t): t is (typeof filtered)[number] => {
          if (!t) return false;
          used.add(t.key);
          return true;
        });
      return { ...g, items };
    }).filter((g) => g.items.length > 0);
    const extra = filtered.filter((t) => !used.has(t.key));
    if (extra.length) out.push({ id: "other", title: "Прочее", keys: [], items: extra });
    return { groups: out, shownCount: filtered.length };
  }, [allTabs, uiV2, prefs.menuMode, showAll, needle, activeKey]);

  const hiddenCount = Math.max(0, allTabs.length - grouped.shownCount);

  return (
    <>
      <PageHead
        title="Настройки"
        sub="Пресеты рендера, баннеры, музыка, субтитры, бренды, промпты, модули, траты Gemini"
      />
      <details className="settings-ui-fold" open={!uiV2 || (typeof window !== "undefined" && window.innerWidth > 760)}>
        <summary className="settings-ui-fold-sum">
          <span>
            Оформление: <b>{uiV2 ? "FABRIC 2.0" : "Старый интерфейс"}</b>
          </span>
          <span className="settings-ui-fold-right">
            <span className="settings-color-dot" style={{ background: resolveAccent(prefs.accent).ac }} aria-hidden />
            <span className="muted">изменить</span>
          </span>
        </summary>
        <div className="settings-ui-bar" role="region" aria-label="Версия интерфейса и акцентный цвет">
        <div className="settings-ui-group">
          <span className="settings-ui-label">Интерфейс</span>
          <div className="settings-ui-seg" role="group" aria-label="Версия интерфейса">
            <button
              type="button"
              className={uiV2 ? "on" : ""}
              aria-pressed={uiV2}
              onClick={() => toggleUiV2(true)}
            >
              Новый (FABRIC 2.0)
            </button>
            <button
              type="button"
              className={!uiV2 ? "on" : ""}
              aria-pressed={!uiV2}
              onClick={() => toggleUiV2(false)}
            >
              Старый
            </button>
          </div>
        </div>

        <div className="settings-ui-group">
          <span className="settings-ui-label">Акцентный цвет</span>
          <div className="settings-ui-colors">
            {ACCENT_PRESETS.map((a) => (
              <button
                key={a.key}
                type="button"
                className={`settings-color-btn${uiV2 && prefs.accent === a.key ? " on" : ""}`}
                title={`${a.label}${uiV2 ? "" : " (включит FABRIC 2.0)"}`}
                onClick={() => {
                  if (!uiV2) toggleUiV2(true);
                  updatePrefs({ accent: a.key });
                }}
              >
                <span className="settings-color-dot" style={{ background: a.ac }} aria-hidden />
                <span>{a.label}</span>
              </button>
            ))}
            <label
              className={`settings-color-btn settings-color-custom${uiV2 && !ACCENT_PRESETS.some((a) => a.key === prefs.accent) ? " on" : ""}`}
              title="Выбрать любой свой цвет"
            >
              <input
                type="color"
                value={resolveAccent(prefs.accent).ac}
                onChange={(e) => {
                  if (!uiV2) toggleUiV2(true);
                  updatePrefs({ accent: e.target.value });
                }}
                aria-label="Свой акцентный цвет"
              />
              <span>Свой</span>
            </label>
          </div>
        </div>
        </div>
      </details>
      {uiV2 ? (
        <div className="settings-mobile-picker">
          <label className="field">
            <span>Раздел настроек</span>
            <select
              className="input"
              value={activeKey}
              onChange={(e) => {
                const found = allTabs.find((t) => t.key === e.target.value);
                if (found) navigate(found.to);
              }}
            >
              {allTabs.map((t) => (
                <option key={t.key} value={t.key}>
                  {t.label}
                </option>
              ))}
            </select>
          </label>
        </div>
      ) : null}
      <div className="settings-layout">
        {!uiV2 ? (
          <nav className="settings-rail" ref={railRef} aria-label="Разделы настроек">
            {allTabs.map((t) => (
              <NavLink
                key={t.key}
                to={t.to}
                className={({ isActive }) => `settings-tab${isActive ? " active" : ""}`}
              >
                {t.label}
              </NavLink>
            ))}
          </nav>
        ) : (
          <nav className="settings-rail settings-rail-v2" ref={railRef} aria-label="Разделы настроек">
            <label className="settings-v2-search">
              <Icon name="search" size={14} />
              <input
                type="search"
                value={search}
                placeholder="Поиск раздела…"
                aria-label="Поиск раздела настроек"
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
            {grouped.groups.map((g) => (
              <div key={g.id} className="settings-v2-group">
                <div className="settings-v2-cap">{g.title}</div>
                {g.items.map((t) => (
                  <NavLink
                    key={t.key}
                    to={t.to}
                    className={({ isActive }) => `settings-tab${isActive ? " active" : ""}`}
                  >
                    {t.label}
                  </NavLink>
                ))}
              </div>
            ))}
            {!grouped.groups.length ? <div className="muted settings-v2-empty">Ничего не найдено</div> : null}
            {!needle && prefs.menuMode === "main" && (hiddenCount > 0 || showAll) ? (
              <button
                type="button"
                className="btn ghost sm settings-v2-all"
                onClick={() => setShowAll((v) => !v)}
              >
                {showAll ? "Свернуть до главных" : `Показать все ${allTabs.length} разделов`}
              </button>
            ) : null}
          </nav>
        )}
        <div className="settings-body">
          <Routes>
            <Route index element={<Navigate to="render" replace />} />
            <Route path="render" element={<RenderPresetsSettings />} />
            <Route path="banners" element={<BannersSettings />} />
            <Route path="audio" element={<AudioSettings />} />
            <Route path="subtitles" element={<SubtitlesSettings />} />
            <Route path="brands" element={<BrandsSettings />} />
            <Route path="prompts" element={<PromptsSettings />} />
            <Route path="defaults" element={<DefaultsSettings />} />
            <Route path="modules" element={<ModulesSettings />} />
            <Route path="hotkeys" element={<HotkeysSettings />} />
            <Route path="voice" element={<VoiceEditSettingsPage />} />
            <Route path="usage" element={<UsageSettings />} />
            <Route path="users" element={<UsersSettings />} />
            <Route path="backup" element={<BackupSettings />} />
            <Route path="proxy" element={<ProxySettings />} />
            <Route
              path="telegram"
              element={telegramOn ? <TelegramSettings /> : <Navigate to="/settings/modules" replace />}
            />
            <Route path="*" element={<Navigate to="/settings/render" replace />} />
          </Routes>
        </div>
      </div>
    </>
  );
}
