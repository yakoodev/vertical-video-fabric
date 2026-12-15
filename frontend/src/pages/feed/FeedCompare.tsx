/**
 * «Сравнить версии» в «Ленте»: два ролика идут вместе — рядом или под шторкой, с одной перемоткой. В отличие от сравнения
 * вслепую (FeedAb) подписи видны: владелец проверяет, что поменялось, а не выбирает лучший.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { FeedVariant, FeedWork } from "@/api/feed";
import { formatDuration } from "@/components/ui";
import { clampOffset, clockFrom, compareLength, compareMaster, correctDrift, sideAt, type CompareClock } from "@/lib/compareSync";

interface Option {
  variant: FeedVariant;
  versionId: number;
  label: string;
  ready: boolean;
}

const FRAME = 1 / 30;

export function compareOptions(work: FeedWork): Option[] {
  return (work.versions ?? []).flatMap((v) =>
    v.variants.map((x) => ({
      variant: x,
      versionId: v.id,
      label: `${v.name} · ${x.label}`,
      ready: x.preview.status === "ready" && Boolean(x.preview.url),
    })),
  );
}

/** Что открыть сразу: свежая версия справа, слева — тот же файл из предыдущей (или просто следующий готовый). */
export function defaultPair(options: Option[]): [number, number] | null {
  const ready = options.filter((o) => o.ready);
  if (ready.length < 2) return null;
  const fresh = ready[0];
  const older = ready.filter((o) => o.versionId !== fresh.versionId);
  const same = older.find((o) => o.variant.label === fresh.variant.label && o.variant.orientation === fresh.variant.orientation);
  const left = same ?? older.find((o) => o.variant.orientation === fresh.variant.orientation) ?? older[0] ?? ready[1];
  return [left.variant.id, fresh.variant.id];
}

function ComparePlayer({ a, b }: { a: Option; b: Option }) {
  const refA = useRef<HTMLVideoElement>(null);
  const refB = useRef<HTMLVideoElement>(null);
  const [mode, setMode] = useState<"side" | "curtain">("side");
  const [split, setSplit] = useState(50);
  const [playing, setPlaying] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [time, setTime] = useState(0);
  const [offset, setOffset] = useState(0);
  const [sound, setSound] = useState<"a" | "b" | "off">("b");
  const [broken, setBroken] = useState("");
  const [durs, setDurs] = useState({ a: a.variant.duration_sec ?? 0, b: b.variant.duration_sec ?? 0 });
  const clock = useMemo<CompareClock>(() => ({ durA: durs.a, durB: durs.b, offset }), [durs, offset]);
  const length = compareLength(clock);

  const place = useCallback(
    (t: number) => {
      const to = Math.min(Math.max(t, 0), length);
      setTime(to);
      if (refA.current) refA.current.currentTime = sideAt(clock, "a", to).time;
      if (refB.current) refB.current.currentTime = sideAt(clock, "b", to).time;
    },
    [clock, length],
  );

  // Один ход на оба ролика: ведёт длинный, второй подгоняется. Если кому-то не хватает данных — ждут оба.
  useEffect(() => {
    const va = refA.current;
    const vb = refB.current;
    if (!playing || !va || !vb) return;
    const lead = compareMaster(clock);
    const master = lead === "a" ? va : vb;
    const follower = lead === "a" ? vb : va;
    const other = lead === "a" ? "b" : "a";
    let frame = 0;
    const start = (v: HTMLVideoElement) => {
      if (v.paused)
        v.play().catch((e: unknown) => {
          // Остановка прямо во время запуска — не ошибка; запрет браузера на звук — пауза.
          if (e instanceof DOMException && e.name === "NotAllowedError") setPlaying(false);
        });
    };
    const tick = () => {
      const t = clockFrom(clock, lead, master.currentTime);
      const want = sideAt(clock, other, t);
      const starving = master.readyState < 3 || (want.live && follower.readyState < 3);
      setWaiting(starving);
      if (starving) {
        master.pause();
        follower.pause();
      } else {
        start(master);
        if (!want.live) {
          follower.pause();
          if (Math.abs(follower.currentTime - want.time) > 0.1) follower.currentTime = want.time;
        } else {
          start(follower);
          const fix = correctDrift(follower.currentTime - want.time);
          if (fix.kind === "seek") follower.currentTime = want.time;
          follower.playbackRate = fix.kind === "rate" ? fix.rate : 1;
        }
      }
      setTime(Math.min(Math.max(t, 0), length));
      if (master.ended || t >= length - 0.01) {
        setPlaying(false);
        return;
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      setWaiting(false);
      va.pause();
      vb.pause();
      va.playbackRate = 1;
      vb.playbackRate = 1;
    };
  }, [playing, clock, length]);

  const toggle = () => {
    if (!playing && time >= length - 0.05) place(0);
    setPlaying(!playing);
  };
  const step = (d: number) => {
    setPlaying(false);
    place(time + d);
  };
  const shift = (n: number) => {
    const next = clampOffset(n);
    setOffset(next);
    if (refB.current) refB.current.currentTime = sideAt({ ...clock, offset: next }, "b", time).time;
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.target instanceof HTMLElement && e.target.closest("input, select, button, [role=slider]")) return;
    if (e.key === " ") toggle();
    else if (e.key === "ArrowLeft") step(e.shiftKey ? -1 : -FRAME);
    else if (e.key === "ArrowRight") step(e.shiftKey ? 1 : FRAME);
    else return;
    e.preventDefault();
  };
  const drag = (e: PointerEvent<HTMLDivElement>) => {
    if (mode !== "curtain") return;
    if (e.type === "pointerdown") e.currentTarget.setPointerCapture(e.pointerId);
    else if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
    const box = e.currentTarget.getBoundingClientRect();
    setSplit(Math.min(Math.max(((e.clientX - box.left) / box.width) * 100, 0), 100));
  };

  const ratio = (o: Option) => (o.variant.width && o.variant.height ? `${o.variant.width} / ${o.variant.height}` : o.variant.orientation === "vertical" ? "9 / 16" : "16 / 9");
  const video = (side: "a" | "b", o: Option) => (
    <video
      ref={side === "a" ? refA : refB}
      src={o.variant.preview.url ?? undefined}
      poster={o.variant.poster_url ?? undefined}
      muted={sound !== side}
      preload="auto"
      playsInline
      onLoadedMetadata={(e) => {
        const d = e.currentTarget.duration;
        if (Number.isFinite(d)) setDurs((x) => ({ ...x, [side]: d }));
      }}
      onError={() => setBroken(o.label)}
    />
  );
  const tall = a.variant.orientation === "vertical" && b.variant.orientation === "vertical";
  return (
    <div className="feed-cmp-player" tabIndex={0} onKeyDown={onKey} aria-label="Сравнение двух роликов">
      <div
        className={`feed-cmp-stage feed-cmp-stage--${mode}${tall ? " tall" : ""}`}
        style={mode === "curtain" ? { aspectRatio: ratio(a) } : undefined}
        onPointerDown={drag}
        onPointerMove={drag}
      >
        <figure className="feed-cmp-pane" style={mode === "side" ? { aspectRatio: ratio(a) } : undefined}>
          {video("a", a)}
          <figcaption>{a.label}</figcaption>
        </figure>
        <figure
          className="feed-cmp-pane feed-cmp-pane--b"
          style={mode === "side" ? { aspectRatio: ratio(b) } : { clipPath: `inset(0 0 0 ${split}%)` }}
        >
          {video("b", b)}
          <figcaption>{b.label}</figcaption>
        </figure>
        {mode === "curtain" ? (
          <div
            className="feed-cmp-curtain"
            style={{ left: `${split}%` }}
            role="slider"
            tabIndex={0}
            aria-label="Шторка"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(split)}
            onKeyDown={(e) => {
              const d = e.key === "ArrowLeft" ? -2 : e.key === "ArrowRight" ? 2 : 0;
              if (!d) return;
              e.preventDefault();
              setSplit((s) => Math.min(Math.max(s + d, 0), 100));
            }}
          />
        ) : null}
      </div>
      {broken ? <p className="feed-cmp-error">Не открылось превью «{broken}». Обновите страницу или выберите другой файл.</p> : null}
      <div className="feed-cmp-bar">
        <button type="button" className="btn primary sm feed-cmp-play" onClick={toggle} disabled={Boolean(broken)}>
          {playing ? (waiting ? "Загружаю…" : "Пауза") : "Играть"}
        </button>
        <button type="button" className="btn ghost sm" onClick={() => step(-FRAME)} title="На кадр назад (←)" aria-label="На кадр назад">
          ‹
        </button>
        <button type="button" className="btn ghost sm" onClick={() => step(FRAME)} title="На кадр вперёд (→)" aria-label="На кадр вперёд">
          ›
        </button>
        <input
          type="range"
          className="feed-cmp-seek"
          min={0}
          max={length || 1}
          step={0.01}
          value={Math.min(time, length || 1)}
          onChange={(e) => place(Number(e.target.value))}
          aria-label="Перемотка обоих роликов"
        />
        <span className="feed-cmp-time">
          {time.toFixed(1)} / {formatDuration(length)}
        </span>
      </div>
      <div className="feed-cmp-opts">
        <div className="feed-cmp-group" role="group" aria-label="Вид">
          <button type="button" className={`btn sm${mode === "side" ? " on" : ""}`} aria-pressed={mode === "side"} onClick={() => setMode("side")}>
            Рядом
          </button>
          <button type="button" className={`btn sm${mode === "curtain" ? " on" : ""}`} aria-pressed={mode === "curtain"} onClick={() => setMode("curtain")}>
            Шторка
          </button>
        </div>
        <label>
          Звук
          <select className="input" value={sound} onChange={(e) => setSound(e.target.value as "a" | "b" | "off")}>
            <option value="a">левый</option>
            <option value="b">правый</option>
            <option value="off">выключен</option>
          </select>
        </label>
        <label title="Если в новой версии начало короче или длиннее, подвиньте правый ролик, чтобы совпали одинаковые места">
          Сдвиг правого, с
          <input
            type="number"
            className="input feed-cmp-offset"
            step={0.1}
            value={offset}
            onChange={(e) => {
              const n = e.target.valueAsNumber;
              if (Number.isFinite(n)) shift(n);
            }}
          />
        </label>
      </div>
    </div>
  );
}

/** Блок у работы: кнопка и сам проигрыватель. Пока нет двух готовых превью — не показывается. */
export function CompareSection({ work }: { work: FeedWork }) {
  const options = useMemo(() => compareOptions(work), [work]);
  const start = defaultPair(options);
  const [pair, setPair] = useState<[number, number] | null>(null);
  if (!start) return null;
  const find = (id: number) => options.find((o) => o.variant.id === id && o.ready);
  const a = pair ? find(pair[0]) : undefined;
  const b = pair ? find(pair[1]) : undefined;
  const select = (value: number, label: string, set: (id: number) => void) => (
    <select className="input" value={value} onChange={(e) => set(Number(e.target.value))} aria-label={label}>
      {options.map((o) => (
        <option key={o.variant.id} value={o.variant.id} disabled={!o.ready}>
          {o.label}
          {o.ready ? "" : " (превью ещё нет)"}
        </option>
      ))}
    </select>
  );
  return (
    <section className="feed-ver feed-cmp">
      <div className="feed-ab-work-head">
        <strong>Сравнить версии</strong>
        <button type="button" className="btn sm" onClick={() => setPair(pair ? null : start)}>
          {pair ? "Закрыть" : "Открыть рядом"}
        </button>
      </div>
      {pair ? (
        <>
          <div className="feed-cmp-pick">
            {select(pair[0], "Левый ролик", (id) => setPair([id, pair[1]]))}
            <button type="button" className="btn ghost sm" onClick={() => setPair([pair[1], pair[0]])} title="Поменять местами" aria-label="Поменять местами">
              ⇄
            </button>
            {select(pair[1], "Правый ролик", (id) => setPair([pair[0], id]))}
          </div>
          {a && b ? <ComparePlayer key={`${pair[0]}-${pair[1]}`} a={a} b={b} /> : <p className="muted">У одного из файлов больше нет превью, выберите другой.</p>}
        </>
      ) : null}
    </section>
  );
}
