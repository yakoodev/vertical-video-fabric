import { useEffect, useState, type ReactNode } from "react";
import type { ChatStep } from "@/api/chat";
import { serverTimeMs, stepsWord, workedLabel, workLogLine } from "@/lib/agentRefs";

/** Секунды с начала ответа, раз в секунду. */
function useElapsed(startMs: number | null, running: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [running]);
  return startMs == null ? 0 : Math.max(0, (now - startMs) / 1000);
}

/**
 * Журнал работы агента одной строкой: пока работает — «Думаю… 12 с · 3 шага ›» и что он делает сейчас; кончил —
 * «Работал 3 мин 06 с · 11 шагов ›». Шаги (инструменты, правки) — по клику; ниже идёт сам ответ человеческим текстом.
 */
export function WorkLog({
  steps,
  running,
  startedAt,
  workedSec,
  children,
}: {
  steps: ChatStep[];
  running: boolean;
  /** created_at ответа (время сервера, UTC). */
  startedAt?: string;
  workedSec?: number;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const elapsed = useElapsed(serverTimeMs(startedAt), running);
  const count = steps.filter((s) => s.kind !== "say" && s.tool !== "_say").length;
  const failed = steps.filter((s) => s.ok === false).length;
  if (!running && !steps.length) return null;
  const current = running ? [...steps].reverse().find((s) => s.label) : undefined;
  const line = running
    ? `Думаю… ${workedLabel(elapsed)}${count ? ` · ${count} ${stepsWord(count)}` : ""}`
    : workLogLine(count, workedSec);
  return (
    <div className={`chat-worklog${running ? " live" : ""}${open ? " open" : ""}`}>
      <button
        type="button"
        className="chat-worklog-head"
        aria-expanded={open}
        disabled={!steps.length}
        onClick={() => setOpen((v) => !v)}
        title={steps.length ? (open ? "Свернуть шаги" : "Показать шаги: инструменты и правки") : undefined}
      >
        {running ? <span className="chat-spin" aria-hidden /> : null}
        <span className="chat-worklog-line">{line}</span>
        {failed && !running ? <span className="chat-worklog-bad">· ошибок: {failed}</span> : null}
        {steps.length ? <span className="chat-worklog-chev" aria-hidden>{open ? "⌄" : "›"}</span> : null}
      </button>
      {running && !open && current ? <div className="chat-worklog-now muted">{current.label}</div> : null}
      {open ? <div className="chat-steps chat-worklog-steps">{children}</div> : null}
    </div>
  );
}
