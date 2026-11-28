import { useRef } from "react";
import { formatDuration } from "@/components/ui";
import { type VoiceEdit } from "@/pages/workspace/editor/voice/useVoiceEdit";

const BRAIN_NAME: Record<string, string> = { gemini: "Gemini", claude_api: "Claude", claude_sub: "Claude" };

/** Поверх таймлайна: общие метки (юзер — янтарные, агент — бирюзовые) и каретка агента своим цветом. */
export function VoiceTimelineOverlay({ voice, pps, duration }: { voice: VoiceEdit; pps: number; duration: number }) {
  const drag = useRef<{ id: number; startX: number; t: number; moved: boolean } | null>(null);
  if (!pps) return null;
  const cursor = voice.cursor;
  return (
    <>
      {voice.markers.map((m, i) => (
        <div
          key={m.id}
          className={`ve-marker ve-marker--${m.author}`}
          style={{ left: Math.min(m.t, duration) * pps }}
          title={`Метка ${i + 1}${m.label ? ` «${m.label}»` : ""} · ${formatDuration(m.t)} · ${
            m.author === "agent" ? "поставил агент" : "твоя"
          } — тяни, чтобы сдвинуть; двойной щелчок — убрать`}
        >
          <span
            className="ve-marker-flag"
            onPointerDown={(e) => {
              e.stopPropagation();
              (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
              drag.current = { id: m.id, startX: e.clientX, t: m.t, moved: false };
            }}
            onPointerMove={(e) => {
              const d = drag.current;
              if (!d || d.id !== m.id || !(e.buttons & 1)) return;
              const dx = e.clientX - d.startX;
              if (Math.abs(dx) < 3 && !d.moved) return;
              d.moved = true;
              (e.currentTarget.parentElement as HTMLElement).style.left = `${Math.max(0, Math.min(duration, d.t + dx / pps)) * pps}px`;
            }}
            onPointerUp={(e) => {
              const d = drag.current;
              drag.current = null;
              if (d?.moved) void voice.moveMarker(m.id, Math.max(0, Math.min(duration, d.t + (e.clientX - d.startX) / pps)));
            }}
            onDoubleClick={(e) => {
              e.stopPropagation();
              void voice.deleteMarker(m.id);
            }}
          >
            {i + 1}
            {m.label ? <em>{m.label}</em> : null}
          </span>
        </div>
      ))}
      {cursor ? (
        <div className={`ve-agent-cursor${cursor.live ? " is-live" : ""}`} style={{ left: Math.min(cursor.t, duration) * pps }}>
          <span className="ve-agent-tag">
            🤖 {BRAIN_NAME[voice.brain] ?? "Агент"}
            {cursor.label ? <em>{cursor.label}</em> : null}
          </span>
        </div>
      ) : null}
    </>
  );
}
