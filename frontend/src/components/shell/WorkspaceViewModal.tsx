import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { Icon } from "@/components/Icon";
import { PROJECT_TABS } from "@/lib/tabs";
import { ACCENT_PRESETS, WORKSPACE_PRESETS, resolveAccent, useWorkspacePrefs } from "@/lib/workspacePrefs";

const NAV_ITEMS: readonly { key: string; label: string }[] = [
  { key: "inbox", label: "Входящие" },
  { key: "feed", label: "Лента" },
  { key: "pubs", label: "Публикации и аккаунты" },
  { key: "files", label: "Общие файлы" },
  { key: "automation", label: "Авто" },
  { key: "help", label: "Помощь" },
];

export function WorkspaceViewModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const { uiV2, prefs, updatePrefs, applyPreset, toggleUiV2 } = useWorkspacePrefs();

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const toggleNav = (key: string) => {
    updatePrefs((prev) => {
      const hidden = prev.hiddenNav.includes(key)
        ? prev.hiddenNav.filter((k) => k !== key)
        : [...prev.hiddenNav, key];
      return { ...prev, preset: "custom", hiddenNav: hidden };
    });
  };

  const togglePinnedTab = (key: string) => {
    if (key === "videos") return;
    updatePrefs((prev) => {
      const exists = prev.pinnedProjectTabs.includes(key);
      const nextPinned = exists
        ? prev.pinnedProjectTabs.filter((k) => k !== key)
        : [...prev.pinnedProjectTabs, key];
      return { ...prev, preset: "custom", pinnedProjectTabs: nextPinned };
    });
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal view-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Вид рабочего пространства"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="pub-head">
          <div>
            <h3>Вид рабочего пространства</h3>
            <p className="view-modal-sub">
              Настройте внешний вид, меню и цвет. Включение тяжёлых движков ИИ и воркеров — в «Настройки → Модули».
            </p>
          </div>
          <button type="button" className="pub-x" title="Закрыть" onClick={onClose}>
            ×
          </button>
        </div>

        <section className="view-sec">
          <h4 className="view-sec-title">Цель работы</h4>
          <div className="view-presets">
            {WORKSPACE_PRESETS.map((p) => {
              const active = prefs.preset === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  className={`view-preset-card${active ? " on" : ""}`}
                  onClick={() => applyPreset(p.id)}
                >
                  <span className="view-preset-head">
                    <span>{p.label}</span>
                    {active ? <span className="view-preset-badge">активно</span> : null}
                  </span>
                  <span className="view-preset-desc">{p.desc}</span>
                </button>
              );
            })}
          </div>
        </section>

        <section className="view-row-grid">
          <div className="view-seg-box">
            <h4 className="view-sec-title">Полнота меню</h4>
            <div className="view-seg" role="group" aria-label="Полнота меню">
              <button
                type="button"
                className={prefs.menuMode === "main" ? "on" : ""}
                onClick={() => updatePrefs({ menuMode: "main" })}
              >
                Компактное
              </button>
              <button
                type="button"
                className={prefs.menuMode === "all" ? "on" : ""}
                onClick={() => updatePrefs({ menuMode: "all" })}
              >
                Полное
              </button>
            </div>
          </div>

          <div className="view-seg-box">
            <h4 className="view-sec-title">Редактор монтажа</h4>
            <div className="view-seg" role="group" aria-label="Режим редактора монтажа">
              <button
                type="button"
                className={prefs.editorMode === "basic" ? "on" : ""}
                onClick={() => updatePrefs({ editorMode: "basic" })}
              >
                Базовый
              </button>
              <button
                type="button"
                className={prefs.editorMode === "pro" ? "on" : ""}
                onClick={() => updatePrefs({ editorMode: "pro" })}
              >
                Про
              </button>
            </div>
          </div>
        </section>

        <section className="view-sec">
          <h4 className="view-sec-title">Акцентный цвет</h4>
          <div className="view-swatches">
            {ACCENT_PRESETS.map((a) => (
              <button
                key={a.key}
                type="button"
                className={`view-swatch${prefs.accent === a.key ? " on" : ""}`}
                onClick={() => updatePrefs({ accent: a.key })}
              >
                <span className="view-swatch-dot" style={{ background: a.ac }} aria-hidden />
                <span>{a.label}</span>
              </button>
            ))}
            <label
              className={`view-swatch view-swatch-custom${!ACCENT_PRESETS.some((a) => a.key === prefs.accent) ? " on" : ""}`}
              title="Выбрать любой свой акцентный цвет"
            >
              <input
                type="color"
                value={resolveAccent(prefs.accent).ac}
                onChange={(e) => updatePrefs({ accent: e.target.value })}
                aria-label="Свой акцентный цвет"
              />
              <span>Свой</span>
            </label>
          </div>
        </section>

        <section className="view-sec">
          <h4 className="view-sec-title">Разделы в меню</h4>
          <div className="view-chips">
            {NAV_ITEMS.map((item) => {
              const shown = !prefs.hiddenNav.includes(item.key);
              return (
                <button
                  key={item.key}
                  type="button"
                  className={`view-chip${shown ? " on" : ""}`}
                  aria-pressed={shown}
                  onClick={() => toggleNav(item.key)}
                >
                  {shown ? <Icon name="check" size={13} /> : null}
                  <span>{item.label}</span>
                </button>
              );
            })}
          </div>
        </section>

        <section className="view-sec">
          <h4 className="view-sec-title">Закреплённые вкладки проекта</h4>
          <div className="view-chips">
            {PROJECT_TABS.map((tab) => {
              const pinned = tab.key === "videos" || prefs.pinnedProjectTabs.includes(tab.key);
              return (
                <button
                  key={tab.key}
                  type="button"
                  className={`view-chip${pinned ? " on" : ""}`}
                  aria-pressed={pinned}
                  disabled={tab.key === "videos"}
                  onClick={() => togglePinnedTab(tab.key)}
                >
                  {pinned ? <Icon name="check" size={13} /> : null}
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>
        </section>

        <div className="view-foot">
          <div className="view-foot-links">
            <button
              type="button"
              className="btn ghost sm"
              onClick={() => {
                onClose();
                navigate("/settings/modules");
              }}
            >
              <Icon name="layers" size={14} />
              <span>Модули и движки</span>
            </button>
            {uiV2 ? (
              <button
                type="button"
                className="view-link-btn"
                onClick={() => {
                  toggleUiV2(false);
                  onClose();
                }}
              >
                Старый интерфейс
              </button>
            ) : null}
          </div>
          <button type="button" className="btn primary sm" onClick={onClose}>
            Готово
          </button>
        </div>
      </div>
    </div>
  );
}
