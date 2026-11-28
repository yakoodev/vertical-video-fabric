import { useState } from "react";
import { keyLabel, type VoiceCommand } from "@/api/voiceEdit";
import { type VoiceEdit } from "@/pages/workspace/editor/voice/useVoiceEdit";
import "@/styles/voice-edit.css";

const STATUS: Record<string, string> = {
  pending: "в очереди",
  taken: "Claude взял",
  running: "правит",
  done: "готово",
  failed: "не вышло",
  undone: "отменено",
};

function CommandItem({ cmd, canUndo, onUndo }: { cmd: VoiceCommand; canUndo: boolean; onUndo: () => void }) {
  const steps = cmd.steps.filter((s) => s.kind !== "load");
  return (
    <li className={`ve-cmd ve-cmd--${cmd.status}`}>
      <div className="ve-cmd-head">
        <span className="ve-cmd-text">«{cmd.text}»</span>
        <span className={`ve-badge ve-badge--${cmd.status}`}>{STATUS[cmd.status] ?? cmd.status}</span>
      </div>
      {steps.length ? (
        <ol className="ve-steps">
          {steps.map((s, i) => (
            <li key={i} className={s.ok === false ? "bad" : s.ok == null ? "wait" : ""} title={s.error || undefined}>
              {s.t != null ? <span className="mono">{s.t.toFixed(1)} с</span> : null}
              {s.label}
            </li>
          ))}
        </ol>
      ) : null}
      {cmd.reply ? <div className="ve-reply">{cmd.reply}</div> : null}
      {canUndo ? (
        <button className="btn ghost sm" onClick={onUndo} title="Откатить всю команду (то же, что сказать «отмени»)">
          ↩ Отменить команду
        </button>
      ) : null}
    </li>
  );
}

/** Голосовой монтаж в монтажке: индикатор микрофона и распознанный текст, команда текстом, журнал агента, карточки опасного. */
export function VoicePanel({ voice, playhead }: { voice: VoiceEdit; playhead: () => number }) {
  const [text, setText] = useState("");
  if (voice.clipId == null) return null;
  const busy = voice.phase !== "idle";
  const lastDone = voice.commands.find((c) => c.status === "done" && c.brain !== "service");
  const stateText =
    voice.phase === "recording"
      ? "Слушаю…"
      : voice.phase === "sending"
        ? voice.asr === "browser" ? "Отправляю…" : "Распознаю…"
        : voice.phase === "working"
          ? voice.brain === "claude_sub" ? "Ждёт Claude Code…" : "Агент правит…"
          : `Держи ${keyLabel(voice.pttCode)} и говори`;
  return (
    <>
      <aside className={`ve-dock${voice.logOpen ? "" : " is-collapsed"}`} aria-label="Голосовой монтаж">
        <div className="ve-head">
          <button
            className={`ve-mic ve-mic--${voice.phase}`}
            title={`Держи клавишу ${keyLabel(voice.pttCode)} (или эту кнопку) и говори`}
            onPointerDown={(e) => {
              e.preventDefault();
              void voice.start();
            }}
            onPointerUp={() => voice.stop()}
            onPointerLeave={() => voice.phase === "recording" && voice.stop()}
          >
            <span className="ve-mic-dot" aria-hidden />
            🎙
          </button>
          <div className="ve-state">
            <strong>{stateText}</strong>
            {voice.heard ? <span className="ve-heard">«{voice.heard}»</span> : null}
            {voice.error ? <span className="ve-error">{voice.error}</span> : null}
          </div>
          <button className="btn ghost sm" onClick={() => voice.setLogOpen(!voice.logOpen)} title="Журнал агента">
            {voice.logOpen ? "▾" : "▸"}
          </button>
        </div>
        {voice.logOpen ? (
          <>
            <form
              className="ve-text"
              onSubmit={(e) => {
                e.preventDefault();
                if (!text.trim() || busy) return;
                void voice.sendText(text);
                setText("");
              }}
            >
              <input
                className="input"
                placeholder="или напиши команду: «поставь мем на второй метке»"
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
              <button className="btn sm" disabled={!text.trim() || busy}>
                ⏎
              </button>
              <button
                type="button"
                className="btn ghost sm"
                title="Метка на месте каретки (видна агенту: «на второй метке…»)"
                onClick={() => void voice.addMarker(playhead())}
              >
                ＋ метка
              </button>
            </form>
            <ul className="ve-log">
              {voice.commands.length ? (
                voice.commands.map((c) => (
                  <CommandItem key={c.id} cmd={c} canUndo={c.id === lastDone?.id} onUndo={() => void voice.undo(c.id)} />
                ))
              ) : (
                <li className="muted ve-empty">Здесь будет, что агент сделал по каждой команде.</li>
              )}
            </ul>
          </>
        ) : null}
      </aside>
      {voice.confirmations.length ? (
        <div className="modal-backdrop ve-confirm-backdrop">
          <div className="modal ve-confirm" role="dialog" aria-label="Подтвердить действие агента">
            <strong>Агент просит подтверждения</strong>
            {voice.confirmations.map((c) => (
              <div key={c.id} className="ve-confirm-row">
                <span>
                  <b>{c.label}</b> <span className="muted">— по команде #{c.command_id}</span>
                </span>
                <span style={{ display: "flex", gap: 8 }}>
                  <button className="btn primary sm" onClick={() => void voice.decide(c.id, true)}>
                    Подтвердить
                  </button>
                  <button className="btn sm" onClick={() => void voice.decide(c.id, false)}>
                    Отклонить
                  </button>
                </span>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </>
  );
}
