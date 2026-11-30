/**
 * Сравнение вслепую в «Ленте» (app/feed_ab.py): два варианта без подписей, стороны случайны, владелец выбирает лучший
 * или «одинаково». После выбора видно, где какая версия, и итог остаётся у работы.
 */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { feedApi, feedKeys, type FeedAb, type FeedAbSide, type FeedWork } from "@/api/feed";
import { useToast } from "@/components/Toast";
import { ErrorState, Loading } from "@/components/ui";

const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

/** Дата из базы (UTC без пояса) → «30 нояб., 10:05». */
function when(text: string | null | undefined): string {
  if (!text) return "";
  const date = new Date(`${text.replace(" ", "T").slice(0, 23)}Z`);
  return Number.isNaN(date.getTime()) ? text : date.toLocaleString("ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function AbPlayer({ side, title, won }: { side: FeedAbSide; title: string; won?: boolean }) {
  return (
    <div className={`feed-ab-side${won ? " won" : ""}`}>
      <div className="feed-ab-title">
        <strong>{title}</strong>
        {side.label ? <span className="muted">{side.label}</span> : null}
        {won ? <span className="feed-ab-win">лучше</span> : null}
      </div>
      {side.missing ? (
        <div className="feed-player-wait">Файла больше нет в ленте</div>
      ) : side.preview_url ? (
        <video src={side.preview_url} poster={side.poster_url ?? undefined} controls preload="none" playsInline />
      ) : (
        <div className="feed-player-wait">
          {side.poster_url ? <img src={side.poster_url} alt="" /> : null}
          <span>{side.preview_status === "failed" ? "Превью не собралось" : "Готовлю лёгкое превью…"}</span>
          {side.file_url ? (
            <a className="btn ghost sm" href={side.file_url}>
              Открыть файл
            </a>
          ) : null}
        </div>
      )}
    </div>
  );
}

/** Экран сравнения: смотреть оба, выбрать. До выбора подписей нет. */
export function AbView({ abId, onBack, onOpenWork }: { abId: number; onBack: () => void; onOpenWork: (workId: number) => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [note, setNote] = useState("");
  const ab = useQuery({
    queryKey: feedKeys.ab(abId),
    queryFn: () => feedApi.ab(abId),
    refetchInterval: (q) => (q.state.data && [q.state.data.left, q.state.data.right].some((s) => s.preview_status === "queued" || s.preview_status === "running") ? 5000 : false),
  });
  const pick = useMutation({
    mutationFn: (choice: "left" | "right" | "same") => feedApi.pickAb(abId, { choice, note: note.trim() }),
    onSuccess: (r) => {
      toast.success(`Записано: ${r.result ?? "выбор сохранён"}`);
      void qc.invalidateQueries({ queryKey: feedKeys.all });
    },
    onError: (e) => toast.error(errText(e, "Не удалось сохранить выбор")),
  });
  if (ab.isLoading) return <Loading />;
  if (ab.isError || !ab.data) return <ErrorState error={ab.error} onRetry={() => ab.refetch()} />;
  const a: FeedAb = ab.data;
  const decided = a.status === "decided";
  return (
    <div className="feed-work feed-ab">
      <button type="button" className="btn ghost sm feed-back" onClick={onBack}>
        ← Вся лента
      </button>
      <header className="feed-work-head">
        <h1>Сравнение вслепую</h1>
        <p className="muted">
          {a.work_title && a.work_id ? (
            <button type="button" className="feed-ab-link" onClick={() => onOpenWork(a.work_id!)}>
              {a.work_title}
            </button>
          ) : null}
          {a.work_title ? " · " : ""}
          {a.requested_by === "agent" ? "попросил агент" : "своё"} · {when(a.created_at)}
        </p>
        {a.question ? <p className="feed-ab-question">{a.question}</p> : null}
        {!decided ? <p className="muted">Подписей нет нарочно: какая версия где — покажем после выбора. Стороны выбраны случайно.</p> : null}
      </header>
      <div className="feed-ab-pair">
        <AbPlayer side={a.left} title="Левый" won={decided && a.picked === "left"} />
        <AbPlayer side={a.right} title="Правый" won={decided && a.picked === "right"} />
      </div>
      {decided ? (
        <div className="feed-ab-result">
          <strong>{a.picked === "same" ? "Одинаково" : `Лучше ${a.picked === "left" ? "левый" : "правый"}: ${a.winner_label}`}</strong>
          <span className="muted">
            {a.result} · {when(a.decided_at)}
          </span>
          {a.note ? <p className="feed-verdict">«{a.note}»</p> : null}
        </div>
      ) : (
        <div className="feed-ab-pick">
          <input className="input" placeholder="Почему (необязательно)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} />
          <div className="feed-ab-btns">
            <button type="button" className="btn primary" disabled={pick.isPending} onClick={() => pick.mutate("left")}>
              ← Левый лучше
            </button>
            <button type="button" className="btn" disabled={pick.isPending} onClick={() => pick.mutate("same")}>
              Одинаково
            </button>
            <button type="button" className="btn primary" disabled={pick.isPending} onClick={() => pick.mutate("right")}>
              Правый лучше →
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/** На главной ленты: сравнения, которые ждут выбора владельца. */
export function AbPendingBanner({ onOpen }: { onOpen: (abId: number) => void }) {
  const pending = useQuery({ queryKey: feedKeys.abList({ status: "pending" }), queryFn: () => feedApi.abList({ status: "pending" }), refetchInterval: 60_000 });
  const items = pending.data?.items ?? [];
  if (!items.length) return null;
  return (
    <div className="feed-ab-banner">
      <strong>Сравнить вслепую: {items.length}</strong>
      <div className="feed-ab-banner-list">
        {items.slice(0, 6).map((a) => (
          <button key={a.id} type="button" className="btn sm" onClick={() => onOpen(a.id)} title={a.question || undefined}>
            {a.work_title ?? `Сравнение #${a.id}`}
            {a.question ? ` · ${a.question.slice(0, 40)}` : ""}
          </button>
        ))}
      </div>
    </div>
  );
}

/** У работы: итоги сравнений и кнопка «Сравнить вслепую» (два варианта из её версий). */
export function AbWorkSection({ work, onOpen }: { work: FeedWork; onOpen: (abId: number) => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: feedKeys.abList({ work_id: work.id }), queryFn: () => feedApi.abList({ work_id: work.id }) });
  const variants = (work.versions ?? []).flatMap((v) => v.variants.map((x) => ({ id: x.id, label: `${v.name} · ${x.label}` })));
  const [picking, setPicking] = useState(false);
  const [a, setA] = useState<number>(0);
  const [b, setB] = useState<number>(0);
  const [question, setQuestion] = useState("");
  const create = useMutation({
    mutationFn: () => feedApi.createAb({ variant_a: a, variant_b: b, question: question.trim() || undefined }),
    onSuccess: (r) => {
      setPicking(false);
      void qc.invalidateQueries({ queryKey: feedKeys.all });
      onOpen(r.id);
    },
    onError: (e) => toast.error(errText(e, "Не удалось начать сравнение")),
  });
  const items = list.data?.items ?? [];
  if (variants.length < 2 && !items.length) return null;
  return (
    <section className="feed-ver feed-ab-work">
      <div className="feed-ab-work-head">
        <strong>Сравнения вслепую</strong>
        {variants.length >= 2 ? (
          <button
            type="button"
            className="btn sm"
            onClick={() => {
              setPicking(!picking);
              setA(variants[1]?.id ?? 0);
              setB(variants[0]?.id ?? 0);
            }}
          >
            {picking ? "Отмена" : "Сравнить вслепую"}
          </button>
        ) : null}
      </div>
      {picking ? (
        <form
          className="feed-ab-form"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <select className="input" value={a} onChange={(e) => setA(Number(e.target.value))} aria-label="Вариант A">
            {variants.map((v) => (
              <option key={v.id} value={v.id}>
                {v.label}
              </option>
            ))}
          </select>
          <span className="muted">против</span>
          <select className="input" value={b} onChange={(e) => setB(Number(e.target.value))} aria-label="Вариант B">
            {variants.map((v) => (
              <option key={v.id} value={v.id}>
                {v.label}
              </option>
            ))}
          </select>
          <input className="input feed-ab-q" placeholder="Что сравнить (необязательно): где хук сильнее?" value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={200} />
          <button type="submit" className="btn primary sm" disabled={create.isPending || !a || !b || a === b}>
            Начать — подписи спрячем
          </button>
        </form>
      ) : null}
      {items.length ? (
        <ul className="feed-ab-results">
          {items.map((x) => (
            <li key={x.id}>
              <button type="button" className="feed-ab-link" onClick={() => onOpen(x.id)}>
                {x.status === "decided" ? x.result : "ждёт выбора"}
              </button>
              <span className="muted">
                {x.question ? ` · ${x.question}` : ""} · {when(x.decided_at ?? x.created_at)}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
