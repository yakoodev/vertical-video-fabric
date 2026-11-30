// ИИ-видео, раскадровка: против артефактов у плана — замечания до оплаты, таблица непрерывности, дубли с оценками,
// локальная проверка видео, «Переснять» (своя карточка).
import { useMutation } from "@tanstack/react-query";
import { aivApi, type PlanCheck, type Shot, type Take } from "@/api/aivideo";
import { useToast } from "@/components/Toast";
import { errText, rub, useInvalidate } from "./shared";

const RUBRIC_LABEL: Record<string, string> = { faces: "лица", hands: "руки", motion: "движение", appearance: "тот же вид" };
const SOURCE_LABEL: Record<string, string> = { gemini: "Gemini", local: "без нейросетей", none: "нет оценки" };

function markClass(mark: string | null | undefined) {
  return mark === "✗" || mark === "!" ? "aiv-warn" : "muted";
}

export function PlanChecks({ checks, max = 4 }: { checks?: PlanCheck[]; max?: number }) {
  const shown = (checks ?? []).filter((c) => c.level !== "info");
  if (!shown.length) return null;
  return (
    <>
      {shown.slice(0, max).map((c, i) => (
        <span key={i} className="aiv-warn">
          ⚠ {c.detail}
        </span>
      ))}
      {shown.length > max ? <span className="muted">и ещё {shown.length - max}</span> : null}
    </>
  );
}

function TakeLine({ t, threshold }: { t: Take; threshold: number }) {
  const low = t.score != null && t.score < threshold;
  const parts = Object.entries(t.rubric ?? {}).map(([k, v]) => `${RUBRIC_LABEL[k] ?? k} ${v}`);
  return (
    <span className={low ? "aiv-warn" : "muted"} title={t.lines.map((l) => `${l.mark} ${l.text}`).join("\n")}>
      {t.selected ? "▶ " : ""}дубль {t.take}
      {t.rescue ? " (запасной)" : ""} v{t.version}: {t.score != null ? `${String(t.score).replace(".", ",")}/10` : "—"} ·{" "}
      {SOURCE_LABEL[t.source] ?? t.source}
      {t.verdict ? ` ${t.verdict}` : ""}
      {parts.length ? ` · ${parts.join(", ")}` : ""}
      {t.text_present ? " · надписи в кадре" : ""}
      {t.stale ? " · устарело" : ""}
    </span>
  );
}

export function TakesPanel({ shot, projectId, threshold }: { shot: Shot; projectId: number; threshold: number }) {
  const toast = useToast();
  const invalidate = useInvalidate(projectId);
  const local = useMutation({
    mutationFn: (refId: number) => aivApi.takeCheck(refId),
    onSuccess: (r) => {
      (r.verdict === "✓" ? toast.success : toast.error)(r.lines.map((l) => `${l.mark} ${l.text}`).join("; "));
      invalidate();
    },
    onError: (e) => toast.error(errText(e, "Проверка не удалась")),
  });
  const reshoot = useMutation({
    mutationFn: () => aivApi.reshoot(shot.id),
    onSuccess: (r) => {
      toast.success(
        r.status === "awaiting_approval"
          ? `Пересъёмка ≈ ${rub(r.estimate.total_rub)} — ждёт «Разрешить»`
          : r.status === "approved" || r.status === "in_progress"
            ? r.note
            : "Пересъёмка готова",
      );
      invalidate();
    },
    onError: (e) => toast.error(errText(e, "Не запрошено")),
  });
  const takes = shot.takes ?? [];
  const selected = takes.find((t) => t.selected) ?? null;
  const check = shot.take_check;
  return (
    <>
      <PlanChecks checks={shot.plan_check} />
      {shot.table?.length ? (
        <details className="aiv-more">
          <summary>Таблица непрерывности: {shot.table.map((e) => e.name).join(", ")}</summary>
          {shot.table.map((e) => (
            <span key={e.id} className="muted">
              <b>{e.name}:</b> {e.appearance}
              {e.outfit ? ` · одежда «${e.outfit}» с плана ${e.outfit_since}` : ""}
            </span>
          ))}
        </details>
      ) : null}
      {takes.length > 1 ? takes.map((t) => <TakeLine key={t.ref_id} t={t} threshold={threshold} />) : null}
      {takes.length === 1 && selected?.score != null ? <TakeLine t={selected} threshold={threshold} /> : null}
      {check?.lines?.length ? (
        <details className="aiv-more">
          <summary className={markClass(check.verdict)}>
            Проверка без нейросетей: {check.verdict}
            {check.trim?.tail_sec ? ` · срезать хвост ${String(check.trim.tail_sec).replace(".", ",")} с` : ""}
            {check.trim?.head_frames ? ` · срезать ${check.trim.head_frames} кадр в начале` : ""}
          </summary>
          {check.lines.map((l, i) => (
            <span key={i} className={markClass(l.mark)}>
              {l.mark} {l.text}
            </span>
          ))}
        </details>
      ) : null}
      {selected ? (
        <div className="series-row">
          <button className="btn ghost sm" disabled={local.isPending} onClick={() => local.mutate(selected.ref_id)}
                  title="Чёрные кадры, застывание, битые края, лишние склейки, первый кадр против старта — бесплатно, без сети">
            {local.isPending ? "Проверяю…" : "Проверить без нейросетей"}
          </button>
          <button className={`btn sm${selected.score != null && selected.score < threshold ? " primary" : ""}`} disabled={reshoot.isPending}
                  onClick={() => reshoot.mutate()}
                  title="Новый дубль с заметкой прошлой оценки + зависимые продолжения — своя карточка, платное только после «Разрешить»">
            Переснять{selected.fix ? " с заметкой" : ""}
          </button>
        </div>
      ) : null}
      {selected?.fix && selected.score != null && selected.score < threshold ? (
        <span className="muted">Заметка для пересъёмки: {selected.fix}</span>
      ) : null}
    </>
  );
}
