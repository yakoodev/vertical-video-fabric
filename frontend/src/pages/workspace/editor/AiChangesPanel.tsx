import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { aiChangesApi, aiChangesKey, type AiChangeItem, type AiChangesSession } from "@/api/aiChanges";
import { ApiError } from "@/api/client";
import { qk } from "@/api/keys";
import { type DraftsEditorSession } from "@/pages/workspace/editor/draftsEditorSession";
import "@/styles/ai-changes.css";

const GROUPS: { id: AiChangeItem["group"]; title: string; whole?: string }[] = [
  { id: "layers", title: "Слои" },
  { id: "pieces", title: "Куски", whole: "Вернуть все куски, как были до ИИ" },
  { id: "subtitles", title: "Субтитры", whole: "Вернуть субтитры, как были до ИИ" },
  { id: "settings", title: "Настройки" },
  { id: "meta", title: "Название и описание" },
];
const MARK: Record<AiChangeItem["change"], string> = { added: "+", removed: "−", changed: "~" };
const KIND: Record<AiChangeItem["change"], string> = { added: "добавлено", removed: "убрано", changed: "изменено" };

function clock(t: number): string {
  const s = Math.max(0, t);
  return `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;
}

function summary(s: AiChangesSession): string {
  const parts = [
    s.counts.added ? `+${s.counts.added}` : "",
    s.counts.removed ? `−${s.counts.removed}` : "",
    s.counts.changed ? `~${s.counts.changed}` : "",
  ].filter(Boolean);
  return parts.join(" ");
}

/** «Изменения ИИ»: кнопка в шапке редактора и панель — что сделал ИИ с точки возврата, принять или откатить. */
export function AiChangesButton({ session }: { session: DraftsEditorSession }) {
  const { activePlan, settingsNonce, setSettingsNonce, flushSettings, qc, sourceId, toast, seekClipTime } = session;
  const clipId = activePlan?.id ?? null;
  const [open, setOpen] = useState(false);
  const query = useQuery({
    // settingsNonce: редактор перечитал клип (правка агента, шаг назад) — список тоже.
    queryKey: [...aiChangesKey(clipId ?? 0), settingsNonce],
    queryFn: () => aiChangesApi.get(clipId as number),
    enabled: clipId != null,
    staleTime: 3_000,
    refetchInterval: (q) => (q.state.data?.session ? 20_000 : false),
  });
  const data = query.data?.session ?? null;

  const reload = async () => {
    if (clipId == null) return;
    await qc.invalidateQueries({ queryKey: aiChangesKey(clipId) });
    await qc.invalidateQueries({ queryKey: qk.source(sourceId) });
    await qc.invalidateQueries({ queryKey: ["plan-subtitles"] });
    setSettingsNonce((n) => n + 1);
  };
  const fail = (e: unknown, fallback: string) => {
    toast.error(e instanceof ApiError ? e.message : fallback);
    void reload();
  };

  const accept = useMutation({
    mutationFn: (s: AiChangesSession) => aiChangesApi.accept(clipId as number, s.id),
    onSuccess: async () => {
      toast.success("Правки ИИ приняты");
      setOpen(false);
      if (clipId != null) await qc.invalidateQueries({ queryKey: aiChangesKey(clipId) });
    },
    onError: (e) => fail(e, "Не удалось принять"),
  });
  const revert = useMutation({
    mutationFn: async ({ s, key }: { s: AiChangesSession; key?: string }) => {
      // Незаписанная правка панели сначала уезжает на сервер, иначе автосохранение вернёт откаченное.
      await flushSettings();
      return aiChangesApi.revert(clipId as number, s.id, key);
    },
    onSuccess: async (r, { key }) => {
      toast.success(key ? "Правка откачена · Ctrl+Z вернёт" : "Всё, что сделал ИИ, откачено · Ctrl+Z вернёт");
      if (!r.session) setOpen(false);
      await reload();
    },
    onError: (e) => fail(e, "Не удалось откатить"),
  });

  if (clipId == null || !data) return null;
  const busy = accept.isPending || revert.isPending;
  const total = data.items.length;
  return (
    <>
      <button
        type="button"
        className={`btn aic-btn${open ? " on" : ""}`}
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title="Что сделал ИИ с клипом с точки возврата: принять или откатить"
      >
        Изменения ИИ <span className="aic-btn-count mono">{summary(data) || total}</span>
      </button>
      {open ? (
        <aside className="aic-dock" aria-label="Изменения ИИ">
          <div className="aic-head">
            <div className="aic-head-title">
              <strong>Изменения ИИ</strong>
              <span className="muted aic-origins">{data.origins.map((o) => o.title).join(" · ")}</span>
            </div>
            <button className="btn ghost sm" onClick={() => setOpen(false)} title="Свернуть">
              ✕
            </button>
          </div>
          {data.mixed ? (
            <p className="aic-warn">
              После правок ИИ клип правили вручную. «Откатить всё» вернёт клип к точке возврата и уберёт эти правки тоже.
            </p>
          ) : null}
          <div className="aic-list">
            {GROUPS.map((g) => {
              const items = data.items.filter((i) => i.group === g.id);
              if (!items.length) return null;
              return (
                <section key={g.id} className="aic-group">
                  <div className="aic-group-head">
                    <span>{g.title}</span>
                    {g.whole ? (
                      <button
                        className="btn ghost sm"
                        disabled={busy}
                        onClick={() => revert.mutate({ s: data, key: items[0].revert_key })}
                        title={g.whole}
                      >
                        ↩ Вернуть
                      </button>
                    ) : null}
                  </div>
                  <ul>
                    {items.map((item) => (
                      <li key={item.key} className={`aic-item aic-item--${item.change}`}>
                        <span className="aic-mark mono" title={KIND[item.change]} aria-label={KIND[item.change]}>
                          {MARK[item.change]}
                        </span>
                        <span className="aic-text">
                          <span className="aic-label">{item.label}</span>
                          {item.detail ? <span className="aic-detail muted">{item.detail}</span> : null}
                        </span>
                        {item.t0 != null && item.change !== "removed" ? (
                          <button
                            className="aic-time mono"
                            onClick={() => seekClipTime(item.t0 as number, false)}
                            title="Перейти к этому месту на таймлайне"
                          >
                            {clock(item.t0)}
                          </button>
                        ) : null}
                        {!g.whole && item.revertable ? (
                          <button
                            className="btn ghost sm aic-undo"
                            disabled={busy}
                            onClick={() => revert.mutate({ s: data, key: item.revert_key })}
                            title="Откатить только эту правку"
                          >
                            ↩
                          </button>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })}
          </div>
          {data.steps.length ? (
            <details className="aic-steps">
              <summary className="muted">Шаги ИИ: {data.steps.length}</summary>
              <ol>
                {data.steps.slice(-12).map((s, i) => (
                  <li key={i}>{s.label}</li>
                ))}
              </ol>
            </details>
          ) : null}
          <div className="aic-actions">
            <button className="btn primary sm" disabled={busy} onClick={() => accept.mutate(data)}>
              Принять всё
            </button>
            <button className="btn sm" disabled={busy} onClick={() => revert.mutate({ s: data })}>
              Откатить всё
            </button>
          </div>
        </aside>
      ) : null}
    </>
  );
}
