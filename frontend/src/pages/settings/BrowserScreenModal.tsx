import { useEffect, useRef, useState } from "react";
import type { BrowserProfile } from "@/api/browserProfiles";

interface TabInfo {
  id: string;
  title: string;
  url: string;
}

const VIEW_W = 1280;
const VIEW_H = 720;

const SPECIAL_VK: Record<string, number> = {
  Backspace: 8,
  Tab: 9,
  Enter: 13,
  Escape: 27,
  Space: 32,
  PageUp: 33,
  PageDown: 34,
  End: 35,
  Home: 36,
  ArrowLeft: 37,
  ArrowUp: 38,
  ArrowRight: 39,
  ArrowDown: 40,
  Delete: 46,
};

export function BrowserScreenModal({
  profile,
  onClose,
}: {
  profile: BrowserProfile;
  onClose: () => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const [connected, setConnected] = useState(false);
  const [status, setStatus] = useState("Подключаюсь к экрану браузера…");
  const [urlInput, setUrlInput] = useState("");
  const [tabs, setTabs] = useState<TabInfo[]>([]);
  const [activeTab, setActiveTab] = useState("");
  const [pasteBox, setPasteBox] = useState("");

  useEffect(() => {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/api/browser-profiles/${profile.id}/screen`);
    wsRef.current = ws;

    ws.onopen = () => {
      setConnected(true);
      setStatus("Подключено");
    };
    ws.onclose = () => {
      setConnected(false);
      setStatus("Соединение закрыто");
    };
    ws.onerror = () => {
      setStatus("Ошибка соединения с экраном");
    };
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(String(ev.data));
        if (msg.type === "frame" && msg.data && canvasRef.current) {
          const img = new Image();
          img.onload = () => {
            const ctx = canvasRef.current?.getContext("2d");
            if (ctx && canvasRef.current) {
              ctx.drawImage(img, 0, 0, canvasRef.current.width, canvasRef.current.height);
            }
          };
          img.src = `data:image/jpeg;base64,${msg.data}`;
        } else if (msg.type === "state") {
          setTabs(msg.tabs ?? []);
          setActiveTab(msg.active_tab ?? "");
          if (typeof msg.url === "string") {
            setUrlInput((prev) => (document.activeElement?.getAttribute("data-urlbar") === "1" ? prev : msg.url));
          }
        }
      } catch {
        // ignore malformed frame
      }
    };

    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [profile.id]);

  const send = (payload: Record<string, unknown>) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(payload));
    }
  };

  const toCoords = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = Math.round(((e.clientX - rect.left) / Math.max(1, rect.width)) * VIEW_W);
    const y = Math.round(((e.clientY - rect.top) / Math.max(1, rect.height)) * VIEW_H);
    return { x: Math.max(0, Math.min(VIEW_W, x)), y: Math.max(0, Math.min(VIEW_H, y)) };
  };

  const mapBtn = (b: number) => (b === 2 ? "right" : b === 1 ? "middle" : "left");

  const handleKeyDown = (e: React.KeyboardEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    const modifiers = (e.altKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0);
    if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
      send({ t: "text", text: e.key });
      return;
    }
    const vk = SPECIAL_VK[e.key] ?? e.keyCode ?? 0;
    send({ t: "key", kind: "down", key: e.key, code: e.code, vk, modifiers });
  };

  const handleKeyUp = (e: React.KeyboardEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) return;
    const modifiers = (e.altKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0);
    const vk = SPECIAL_VK[e.key] ?? e.keyCode ?? 0;
    send({ t: "key", kind: "up", key: e.key, code: e.code, vk, modifiers });
  };

  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 9999,
        background: "rgba(10, 12, 18, 0.86)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 16,
      }}
      onClick={onClose}
    >
      <div
        className="card"
        style={{
          width: "min(1260px, 96vw)",
          maxHeight: "94vh",
          display: "flex",
          flexDirection: "column",
          gap: 8,
          padding: 12,
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <strong>{profile.name}</strong>
            <span className="muted" style={{ fontSize: 12 }}>
              CDP :{profile.cdp_port} · {profile.runtime?.exit_ip || profile.last_exit_ip || profile.proxy_display}
            </span>
            <span style={{ fontSize: 12, color: connected ? "var(--ok, #4ade80)" : "var(--warn, #f59e0b)" }}>
              ● {status}
            </span>
          </div>
          <button className="btn ghost sm" onClick={onClose}>
            Закрыть
          </button>
        </div>

        {/* Вкладки */}
        <div style={{ display: "flex", gap: 4, overflowX: "auto", alignItems: "center" }}>
          {tabs.map((tab) => (
            <div
              key={tab.id}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 4,
                padding: "3px 8px",
                borderRadius: 6,
                fontSize: 12,
                cursor: "pointer",
                background: tab.id === activeTab ? "var(--accent, #ff8a4c)" : "rgba(255,255,255,0.08)",
                color: tab.id === activeTab ? "#111" : "inherit",
                maxWidth: 220,
              }}
              onClick={() => send({ t: "switch_tab", tab_id: tab.id })}
            >
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {tab.title || tab.url || "Вкладка"}
              </span>
              {tabs.length > 1 ? (
                <button
                  style={{ background: "none", border: "none", color: "inherit", cursor: "pointer", padding: 0 }}
                  onClick={(e) => {
                    e.stopPropagation();
                    send({ t: "close_tab", tab_id: tab.id });
                  }}
                >
                  ×
                </button>
              ) : null}
            </div>
          ))}
          <button className="btn ghost sm" onClick={() => send({ t: "new_tab", url: "about:blank" })}>
            +
          </button>
        </div>

        {/* Адресная строка */}
        <form
          style={{ display: "flex", gap: 6, alignItems: "center" }}
          onSubmit={(e) => {
            e.preventDefault();
            send({ t: "navigate", url: urlInput });
            canvasRef.current?.focus();
          }}
        >
          <button type="button" className="btn ghost sm" onClick={() => send({ t: "back" })}>
            ←
          </button>
          <button type="button" className="btn ghost sm" onClick={() => send({ t: "forward" })}>
            →
          </button>
          <button type="button" className="btn ghost sm" onClick={() => send({ t: "reload" })}>
            ↻
          </button>
          <input
            className="input"
            data-urlbar="1"
            style={{ flex: 1 }}
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            placeholder="https://studio.youtube.com или https://www.tiktok.com"
          />
          <button type="submit" className="btn sm primary">
            Открыть
          </button>
        </form>

        {/* Живой экран */}
        <div style={{ position: "relative", background: "#090b10", borderRadius: 8, overflow: "hidden", textAlign: "center" }}>
          <canvas
            ref={canvasRef}
            width={VIEW_W}
            height={VIEW_H}
            tabIndex={0}
            style={{
              width: "100%",
              maxHeight: "64vh",
              objectFit: "contain",
              display: "block",
              outline: "none",
              cursor: "default",
            }}
            onMouseDown={(e) => {
              e.currentTarget.focus();
              const { x, y } = toCoords(e);
              send({ t: "mouse", kind: "down", x, y, button: mapBtn(e.button), clicks: e.detail || 1 });
            }}
            onMouseUp={(e) => {
              const { x, y } = toCoords(e);
              send({ t: "mouse", kind: "up", x, y, button: mapBtn(e.button), clicks: e.detail || 1 });
            }}
            onMouseMove={(e) => {
              if (e.buttons > 0) {
                const { x, y } = toCoords(e);
                send({ t: "mouse", kind: "move", x, y });
              }
            }}
            onWheel={(e) => {
              const { x, y } = toCoords(e);
              send({ t: "wheel", x, y, dx: e.deltaX, dy: e.deltaY });
            }}
            onContextMenu={(e) => e.preventDefault()}
            onKeyDown={handleKeyDown}
            onKeyUp={handleKeyUp}
          />
        </div>

        {/* Быстрая вставка текста (удобно для логина/пароля/русского ввода) */}
        <form
          style={{ display: "flex", gap: 6, alignItems: "center" }}
          onSubmit={(e) => {
            e.preventDefault();
            if (pasteBox) {
              send({ t: "text", text: pasteBox });
              setPasteBox("");
              canvasRef.current?.focus();
            }
          }}
        >
          <input
            className="input"
            style={{ flex: 1 }}
            value={pasteBox}
            onChange={(e) => setPasteBox(e.target.value)}
            placeholder="Вставить текст в активное поле браузера (Enter — отправить)…"
          />
          <button type="submit" className="btn sm" disabled={!pasteBox}>
            Вставить в браузер
          </button>
          <button type="button" className="btn ghost sm" onClick={() => send({ t: "navigate", url: "https://browserleaks.com/ip" })}>
            Проверить IP
          </button>
          <button type="button" className="btn ghost sm" onClick={() => send({ t: "navigate", url: "https://bot.sannysoft.com/" })}>
            Тест антибота
          </button>
        </form>
      </div>
    </div>
  );
}
