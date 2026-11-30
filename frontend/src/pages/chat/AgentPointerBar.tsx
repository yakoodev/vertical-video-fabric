import { useState } from "react";
import {
  addComposerRef,
  highlightRef,
  removeComposerRef,
  usePointerSource,
  usePointerVersion,
} from "@/lib/agentPointers";
import { refIcon, refLabel, refTime, refTitle, type AgentRef } from "@/lib/agentRefs";

/** Плашка «показать агенту»: клик — подсветить в монтажке, ✕ — убрать из поля ввода. */
export function RefPill({ item, onOpen, onRemove }: { item: AgentRef; onOpen?: () => void; onRemove?: () => void }) {
  return (
    <span className={`chat-ref chat-ref--${item.kind}`}>
      <button type="button" className="chat-ref-main" onClick={onOpen} title={refTitle(item)} disabled={!onOpen}>
        <span className="chat-ref-ico" aria-hidden>
          {refIcon(item)}
        </span>
        <span className="chat-ellipsis">{refLabel(item)}</span>
      </button>
      {onRemove ? (
        <button type="button" className="chat-ref-x" onClick={onRemove} aria-label={`Убрать: ${refLabel(item)}`} title="Убрать">
          ✕
        </button>
      ) : null}
    </span>
  );
}

/** Плашки в поле ввода чата клипа. */
export function ComposerRefs({ clipId, refs }: { clipId: number; refs: AgentRef[] }) {
  if (!refs.length) return null;
  return (
    <div className="chat-refs" aria-label="Что показано агенту">
      {refs.map((r, i) => (
        <RefPill key={`${r.kind}-${i}`} item={r} onOpen={() => highlightRef(clipId, r)} onRemove={() => removeComposerRef(clipId, r)} />
      ))}
    </div>
  );
}

/**
 * «Показать агенту» под полем ввода: выделенное, момент курсора, отрезок, область кадра. Видно, только пока монтажка
 * этого клипа открыта — она и отвечает, что выделено.
 */
export function PointerTools({ clipId, disabled }: { clipId: number; disabled?: boolean }) {
  const source = usePointerSource(clipId);
  usePointerVersion(); // выделение в монтажке поменялось — перечитать snapshot()
  const [note, setNote] = useState("");
  if (!source) return null;
  const { selection, moment } = source.snapshot();
  const rangeStart = source.rangeStart();
  const say = (text: string) => {
    setNote(text);
    window.setTimeout(() => setNote((v) => (v === text ? "" : v)), 4000);
  };
  return (
    <div className="chat-pointer-tools" role="toolbar" aria-label="Показать агенту">
      <span className="chat-pointer-cap muted">Показать:</span>
      <button
        type="button"
        className="chat-pointer-btn"
        disabled={disabled || !selection}
        title={selection ? `${refLabel(selection)} — агент поймёт, о чём речь` : "Выделите слой или блок на таймлайне"}
        onClick={() => {
          const fresh = source.snapshot().selection;
          if (fresh) addComposerRef(clipId, fresh);
        }}
      >
        ◧ Выделенное
      </button>
      <button
        type="button"
        className="chat-pointer-btn"
        disabled={disabled}
        title={`Секунда курсора (${moment.kind === "moment" ? refTime(moment.t) : ""}) — «здесь», «в этот момент»`}
        onClick={() => addComposerRef(clipId, source.snapshot().moment)}
      >
        ⏱ Момент
      </button>
      <button
        type="button"
        className={`chat-pointer-btn${rangeStart != null ? " on" : ""}`}
        disabled={disabled}
        title={
          rangeStart != null
            ? `Начало ${refTime(rangeStart)} — подведите курсор к концу и нажмите ещё раз (то же место — отмена)`
            : "Отрезок: выделенный блок таймлайна, а без него — два нажатия: начало и конец по курсору"
        }
        onClick={() => {
          const r = source.markRange();
          if (r === "started") say("Начало отмечено — подведите курсор к концу и нажмите «Отрезок» ещё раз");
          else if (r) addComposerRef(clipId, r);
        }}
      >
        ↔ {rangeStart != null ? `от ${refTime(rangeStart)}…` : "Отрезок"}
      </button>
      <button
        type="button"
        className="chat-pointer-btn"
        disabled={disabled}
        title="Обвести область кадра на превью — агент получит её координаты"
        onClick={() => {
          source.startArea();
          say("Обведите мышью область на превью кадра (Esc — отмена)");
        }}
      >
        ▭ Область
      </button>
      {note ? <span className="chat-pointer-note muted">{note}</span> : null}
    </div>
  );
}
