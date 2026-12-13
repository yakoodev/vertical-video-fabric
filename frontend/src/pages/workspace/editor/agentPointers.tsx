import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { frameSize } from "@/motion";
import {
  addComposerRef,
  composerRefs,
  pointersChanged,
  registerPointerSource,
  useComposerRefs,
  usePointerVersion,
  type EditorPointerSource,
} from "@/lib/agentPointers";
import { areaFromDrag, refTime, type AgentRef } from "@/lib/agentRefs";
import { pieceBounds } from "@/pages/workspace/ClipTimeline";
import { boxExtent, layerTitle } from "@/pages/workspace/motion/edit";
import { selectionBoxes } from "@/pages/workspace/preview/frame";
import { type DraftsEditorSession } from "@/pages/workspace/editor/draftsEditorSession";
import { focusFrameMarks } from "@/pages/workspace/editor/frameMarks";
import "@/styles/agent-pointers.css";

/**
 * «Показать агенту» в монтажке: выделенное, момент, отрезок и область кадра — плашками в чат клипа;
 * клик по плашке подсвечивает своё здесь (выделяет слой, ставит курсор, показывает отрезок или область).
 * Монтажка же сообщает серверу, что выделено, — агенты по MCP читают это инструментом editor_pointers.
 */

type Flash =
  | { kind: "area"; ref: Extract<AgentRef, { kind: "area" }>; until: number }
  | { kind: "range"; start: number; end: number; until: number }
  | { kind: "moment"; t: number; until: number };

const FLASH_MS = 4500;
const SYNC_MS = 700;
const r2 = (v: number) => Number(v.toFixed(2));

export function useAgentPointers(session: DraftsEditorSession) {
  const live = useRef(session);
  live.current = session;
  const clipId = session.activePlan?.id ?? null;
  const [areaMode, setAreaMode] = useState(false);
  const [flash, setFlash] = useState<Flash | null>(null);
  const rangeMark = useRef<number | null>(null);

  /** Выделенное на таймлайне как ссылка для агента. */
  const selectionRef = (): AgentRef | null => {
    const { tlSelected, layers, activePlan, inserts, subLines, mute, camera } = live.current;
    if (!tlSelected) return null;
    if (tlSelected.kind === "layer") {
      const l = layers.find((x) => x.id === tlSelected.id);
      return l
        ? { kind: "layer", id: l.id, label: layerTitle(l), layer_type: l.type, start: r2(l.start), end: r2(l.end), track: l.track ?? 0 }
        : null;
    }
    const i = tlSelected.index;
    if (tlSelected.kind === "piece") {
      const b = pieceBounds(activePlan?.segments ?? [])[i];
      return b ? { kind: "range", start: r2(b.start), end: r2(b.end), label: `Кусок ${i + 1}`, sel: { kind: "piece", index: i } } : null;
    }
    if (tlSelected.kind === "sub") {
      const s = subLines[i];
      return s ? { kind: "range", start: r2(s.start), end: r2(s.end), label: `Строка «${s.text.slice(0, 24)}»`, sel: { kind: "sub", index: i } } : null;
    }
    if (tlSelected.kind === "insert") {
      const ins = inserts[i];
      return ins ? { kind: "range", start: r2(ins.at), end: r2(ins.at + ins.duration), label: `Вставка ${i + 1}`, sel: { kind: "insert", index: i } } : null;
    }
    if (tlSelected.kind === "mute") {
      const m = mute[i];
      return m ? { kind: "range", start: r2(m.start), end: r2(m.end), label: "Тишина", sel: { kind: "mute", index: i } } : null;
    }
    const key = camera[i];
    return key ? { kind: "moment", t: r2(key.t), label: "Ключ камеры" } : null;
  };

  const momentRef = (): AgentRef => ({ kind: "moment", t: r2(live.current.clipTimeExact()) });

  // Источник указателей для чата этого клипа: живёт, пока клип открыт в монтажке.
  useEffect(() => {
    if (clipId == null) return;
    rangeMark.current = null;
    const source: EditorPointerSource = {
      snapshot: () => ({ selection: selectionRef(), moment: momentRef() }),
      startArea: () => setAreaMode(true),
      rangeStart: () => rangeMark.current,
      markRange: () => {
        const sel = selectionRef();
        if (sel?.kind === "range") return sel;
        if (sel?.kind === "layer" && sel.start != null && sel.end != null) {
          return { kind: "range", start: sel.start, end: sel.end, label: sel.label };
        }
        const now = r2(live.current.clipTimeExact());
        const mark = rangeMark.current;
        if (mark == null) {
          rangeMark.current = now;
          pointersChanged();
          return "started";
        }
        rangeMark.current = null;
        pointersChanged();
        if (Math.abs(now - mark) < 0.1) return null; // то же место — отмена
        return { kind: "range", start: Math.min(mark, now), end: Math.max(mark, now) };
      },
      highlight: (ref) => {
        const s = live.current;
        const until = Date.now() + FLASH_MS;
        if (ref.kind === "layer") {
          const l = s.layers.find((x) => x.id === ref.id);
          if (!l) {
            s.toast.push("Этого слоя уже нет в клипе", "info");
            return;
          }
          s.setTlSelected({ kind: "layer", id: l.id });
          const now = s.clipTimeExact();
          if (now < l.start || now > l.end) s.seekClipTime(l.start + Math.min(0.6, (l.end - l.start) / 2), false);
          return;
        }
        if (ref.kind === "moment") {
          s.seekClipTime(ref.t, false);
          setFlash({ kind: "moment", t: ref.t, until });
          return;
        }
        if (ref.kind === "range") {
          if (ref.sel) s.setTlSelected({ kind: ref.sel.kind, index: ref.sel.index });
          s.seekClipTime(ref.start, false);
          setFlash({ kind: "range", start: ref.start, end: ref.end, until });
          return;
        }
        if (ref.kind === "marks") {
          // Пометки на кадре: курсор на их кадр, метки поверх превью, строка в списке пометок.
          focusFrameMarks(ref.id);
          return;
        }
        if (ref.t != null) s.seekClipTime(ref.t, false);
        setFlash({ kind: "area", ref, until });
      },
    };
    return registerPointerSource(clipId, source);
  }, [clipId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!flash) return;
    const id = window.setTimeout(() => setFlash(null), Math.max(0, flash.until - Date.now()));
    return () => window.clearTimeout(id);
  }, [flash]);

  // Выделение поменялось — кнопки «Показать» в чате перечитывают, что выделено.
  const tl = session.tlSelected;
  const selKey = tl ? `${tl.kind}:${"id" in tl ? tl.id : tl.index}` : "";
  useEffect(() => pointersChanged(), [selKey]);

  // Указатели — серверу (для агентов по MCP: editor_pointers). Только когда что-то поменялось.
  const refs = useComposerRefs(clipId);
  const sent = useRef("");
  useEffect(() => {
    if (clipId == null) return;
    const push = () => {
      if (document.hidden) return;
      const s = live.current;
      const body = {
        playhead: r2(s.clipTimeExact()),
        playing: Boolean(s.montageWant || s.srcPlaying),
        selection: selectionRef(),
        items: composerRefs(clipId),
      };
      const isIdleInitial = !sent.current && !body.playing && !body.selection && !body.items.length && body.playhead === 0;
      if (isIdleInitial) return;
      const json = JSON.stringify(body);
      if (json === sent.current) return;
      sent.current = json;
      // Не дошло — не долбим тем же: уйдёт со следующим изменением (курсор, выделение, плашки).
      void api.put(`/api/editor/pointers/${clipId}`, body).catch(() => undefined);
    };
    const first = window.setTimeout(push, SYNC_MS);
    const id = window.setInterval(push, 3000);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(id);
    };
  }, [clipId, selKey, refs]); // eslint-disable-line react-hooks/exhaustive-deps

  /** «Спросить ИИ про это»: плашка в поле чата клипа, открыть вкладку «ИИ». */
  const askAbout = (ref: AgentRef) => {
    const s = live.current;
    if (clipId == null) return;
    addComposerRef(clipId, ref);
    if (s.moduleOn("editor_agent")) s.setLibTab("ai");
    else s.toast.push("ИИ-ассистент монтажа выключен в модулях — плашка ждёт в чате клипа", "info");
  };

  return { clipId, areaMode, setAreaMode, flash, askAbout, selectionRef, rangeMark };
}

export type AgentPointers = ReturnType<typeof useAgentPointers>;

/**
 * Поверх кадра превью: протяг «▭ Область», подсветка области из плашки, кнопка «✦ Спросить» у выделенного слоя.
 * Кладётся внутрь .ed-phone-screen.
 */
export function AgentPreviewOverlay({ session, pointers }: { session: DraftsEditorSession; pointers: AgentPointers }) {
  const { areaMode, setAreaMode, flash, askAbout } = pointers;
  const { w: fw, h: fh } = frameSize(session.aspect);
  const [drag, setDrag] = useState<{ a: { x: number; y: number }; b: { x: number; y: number } } | null>(null);
  const askRef = useRef<HTMLButtonElement>(null);
  const layerSelected = session.tlSelected?.kind === "layer";

  useEffect(() => {
    if (!areaMode) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        setDrag(null);
        setAreaMode(false);
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [areaMode, setAreaMode]);

  // Кнопка «Спросить» едет за рамкой выделенного слоя (её рисует превью каждый кадр).
  useEffect(() => {
    if (!layerSelected || areaMode) return;
    let raf = 0;
    const tick = () => {
      const btn = askRef.current;
      const ov = session.phoneOverlayRef.current;
      const box = ov ? selectionBoxes.get(ov) : null;
      if (btn && ov) {
        if (!box) btn.style.display = "none";
        else {
          // Справа от верхнего правого уголка; не влезает — слева от левого; иначе — под рамкой, ниже плашки размера
          // (над рамкой — ручка поворота, её не закрываем).
          btn.style.display = "";
          const { ex, ey } = boxExtent(box);
          const cw = ov.clientWidth;
          const ch = ov.clientHeight;
          const kx = cw / ov.width;
          const ky = ch / ov.height;
          const left = (box.cx - ex) * kx;
          const right = (box.cx + ex) * kx;
          const top = (box.cy - ey) * ky;
          const bottom = (box.cy + ey) * ky;
          const bw = btn.offsetWidth;
          const bh = btn.offsetHeight;
          let x: number;
          let y = top - bh / 2;
          if (right + 10 + bw <= cw) x = right + 10;
          else if (left - 10 - bw >= 0) x = left - 10 - bw;
          else {
            x = Math.min(cw - bw - 4, Math.max(4, (left + right) / 2 - bw / 2));
            y = bottom + 34 + bh <= ch ? bottom + 34 : top - bh - 34;
          }
          y = Math.max(4, Math.min(ch - bh - 4, y));
          btn.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [layerSelected, areaMode, session.phoneOverlayRef]);

  const point = (e: React.PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    return { x: (e.clientX - r.left) / (r.width || 1), y: (e.clientY - r.top) / (r.height || 1) };
  };
  const rectStyle = (a: { x: number; y: number }, b: { x: number; y: number }) => ({
    left: `${Math.min(a.x, b.x) * 100}%`,
    top: `${Math.min(a.y, b.y) * 100}%`,
    width: `${Math.abs(b.x - a.x) * 100}%`,
    height: `${Math.abs(b.y - a.y) * 100}%`,
  });

  return (
    <>
      {areaMode ? (
        <div
          className="ap-area-catch"
          title="Обведите область кадра — агент получит её координаты (Esc — отмена)"
          onPointerDown={(e) => {
            e.preventDefault();
            e.currentTarget.setPointerCapture?.(e.pointerId);
            const p = point(e);
            setDrag({ a: p, b: p });
          }}
          onPointerMove={(e) => {
            if (drag && e.buttons & 1) setDrag({ ...drag, b: point(e) });
          }}
          onPointerUp={(e) => {
            const d = drag ? { ...drag, b: point(e) } : null;
            setDrag(null);
            if (!d) return;
            const ref = areaFromDrag(d.a, d.b, fw, fh, session.clipTimeExact(), session.aspect);
            if (!ref) return; // случайный клик — ждём настоящий протяг
            setAreaMode(false);
            askAbout(ref);
          }}
        >
          <span className="ap-area-hint">Обведите область · Esc — отмена</span>
          {drag ? <div className="ap-area-rect" style={rectStyle(drag.a, drag.b)} /> : null}
        </div>
      ) : null}
      {flash?.kind === "area" ? (
        <div
          className="ap-area-rect ap-area-flash"
          style={{
            left: `${(flash.ref.x / flash.ref.fw) * 100}%`,
            top: `${(flash.ref.y / flash.ref.fh) * 100}%`,
            width: `${(flash.ref.w / flash.ref.fw) * 100}%`,
            height: `${(flash.ref.h / flash.ref.fh) * 100}%`,
          }}
        />
      ) : null}
      {layerSelected && !areaMode ? (
        <button
          ref={askRef}
          type="button"
          className="ap-ask"
          style={{ display: "none" }}
          title="Спросить ИИ-ассистента про этот слой: он получит его id и время"
          onPointerDown={(e) => e.stopPropagation()}
          onClick={() => {
            const ref = pointers.selectionRef();
            if (ref) askAbout(ref);
          }}
        >
          ✦ Спросить
        </button>
      ) : null}
    </>
  );
}

/** На таймлайне: начало отмеченного отрезка и подсвеченный из плашки отрезок/момент. */
export function PointerTimelineBand({ pointers, pps, duration }: { pointers: AgentPointers; pps: number; duration: number }) {
  usePointerVersion(); // начало отрезка живёт в ref: перерисовка — по сигналу доски
  const mark = pointers.rangeMark.current;
  const f = pointers.flash;
  if (!pps) return null;
  return (
    <>
      {mark != null ? (
        <div className="ap-tl-mark" style={{ left: Math.min(mark, duration) * pps }} title={`Начало отрезка для агента: ${refTime(mark)}`} />
      ) : null}
      {f?.kind === "range" ? (
        <div className="ap-tl-band" style={{ left: f.start * pps, width: Math.max(2, (Math.min(f.end, duration) - f.start) * pps) }} />
      ) : null}
      {f?.kind === "moment" ? <div className="ap-tl-mark ap-tl-flash" style={{ left: Math.min(f.t, duration) * pps }} /> : null}
    </>
  );
}
