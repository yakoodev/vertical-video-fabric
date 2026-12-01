/**
 * «Как в референсе?» на вкладке «Проверка»: клип против референса проекта цифрами (app/reference_compare.py — то же,
 * что MCP `compare_to_reference`) и лист «референс и наш» (MCP `reference_compare_sheet`).
 *
 * Цифры — одной меркой для обоих: склеек в минуту, средний план, доля планов с движением камеры, надписи (оценка по
 * картинке), громкость. ! — расходится с рефом, ✓ — похоже. Время в находках — секунды готового файла.
 */
import { useEffect, useState } from "react";
import { ApiError } from "@/api/client";
import { clipQcApi, type RefCompareResult, type RefOption, type RefSheet } from "@/api/clipQc";
import { useToast } from "@/components/Toast";

type Props = { clipPlanId: number };

const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)} %`);

export function RefCompareBlock({ clipPlanId }: Props) {
  const toast = useToast();
  const [refs, setRefs] = useState<RefOption[]>([]);
  const [refId, setRefId] = useState<number | undefined>(undefined);
  const [result, setResult] = useState<RefCompareResult | null>(null);
  const [sheet, setSheet] = useState<RefSheet | null>(null);
  const [busy, setBusy] = useState<"" | "compare" | "sheet">("");

  useEffect(() => {
    let alive = true;
    setResult(null);
    setSheet(null);
    clipQcApi
      .refCompareLast(clipPlanId)
      .then((res) => {
        if (!alive) return;
        setRefs(res.references);
        setResult(res.result);
        const first = res.result?.reference_id ?? res.references.find((r) => r.pinned)?.id ?? res.references[0]?.id;
        setRefId(first);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [clipPlanId]);

  const fail = (e: unknown, fallback: string) => toast.error(e instanceof ApiError ? e.message : fallback);

  const compare = async () => {
    setBusy("compare");
    try {
      const res = await clipQcApi.refCompare(clipPlanId, refId);
      setResult(res.result);
      setRefs(res.references);
    } catch (e) {
      fail(e, "Не удалось сравнить с референсом");
    } finally {
      setBusy("");
    }
  };

  const makeSheet = async () => {
    setBusy("sheet");
    try {
      setSheet(await clipQcApi.refSheet(clipPlanId, refId));
    } catch (e) {
      fail(e, "Не удалось собрать лист");
    } finally {
      setBusy("");
    }
  };

  if (!refs.length && !result) {
    return (
      <div className="qc-refcmp">
        <span className="insp-section-title">Как в референсе?</span>
        <p className="cut-empty">У проекта нет готового видео-референса — их добавляют во вкладке проекта «Референсы».</p>
      </div>
    );
  }

  const shown = (result?.findings ?? []).filter((f) => f.status !== "ok");
  return (
    <div className="qc-refcmp">
      <span className="insp-section-title">Как в референсе?</span>
      <div className="lint-run qc-refcmp-bar">
        {refs.length > 1 ? (
          <select
            className="input qc-refcmp-select"
            value={refId ?? ""}
            aria-label="Референс"
            onChange={(e) => setRefId(Number(e.target.value) || undefined)}
          >
            {refs.map((r) => (
              <option key={r.id} value={r.id}>
                {r.pinned ? "★ " : ""}
                {r.title}
              </option>
            ))}
          </select>
        ) : null}
        <button type="button" className="btn sm" disabled={!!busy} onClick={() => void compare()}>
          {busy === "compare" ? "Сравниваю…" : "Сравнить цифрами"}
        </button>
        <button type="button" className="btn sm ghost" disabled={!!busy} onClick={() => void makeSheet()}>
          {busy === "sheet" ? "Собираю…" : "Кадры рядом"}
        </button>
      </div>

      {result ? (
        <>
          <div className="lint-summary">
            «{result.reference_title || `референс #${result.reference_id}`}» ·{" "}
            {result.basis === "render" ? `рендер #${result.render_clip_id}` : "по плану (рендера нет)"} ·{" "}
            {result.checked_at}
            {result.render_stale ? <div className="cut-dim">⚠ {result.render_stale}</div> : null}
          </div>
          <table className="qc-table qc-refcmp-table">
            <thead>
              <tr>
                <th />
                <th>Реф</th>
                <th>Наш</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>склеек в минуту</th>
                <td>{result.reference.cuts_per_min}</td>
                <td>{result.ours.cuts_per_min}</td>
              </tr>
              <tr>
                <th>средний план</th>
                <td>{result.reference.shot_mean} с</td>
                <td>{result.ours.shot_mean} с</td>
              </tr>
              <tr>
                <th>камера в движении</th>
                <td>{pct(result.reference.camera?.moving_share)}</td>
                <td>{pct(result.ours.camera?.moving_share)}</td>
              </tr>
              <tr>
                <th>кадров с надписью</th>
                <td>{pct(result.reference.text?.frames_share)}</td>
                <td>{pct(result.ours.text?.frames_share)}</td>
              </tr>
              <tr>
                <th>громкость</th>
                <td>{result.reference.loudness?.integrated_lufs ?? "—"} LUFS</td>
                <td>{result.ours.loudness?.integrated_lufs ?? "—"} LUFS</td>
              </tr>
            </tbody>
          </table>
          {shown.length ? (
            <ul className="qc-list">
              {shown.map((f) => (
                <li key={f.check} className={`qc-item qc-${f.status}`}>
                  <span className="qc-mark">{f.mark}</span>
                  <span className="qc-text">
                    <b>{f.label}</b> · {f.text}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="cut-empty">По цифрам похоже на референс.</p>
          )}
          {result.not_checked.length ? (
            <details className="qc-block">
              <summary>Не сравнивалось ({result.not_checked.length})</summary>
              <ul className="lint-skip">
                {result.not_checked.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ul>
            </details>
          ) : null}
        </>
      ) : null}

      {sheet ? (
        <figure className="qc-sheet">
          <a href={sheet.url} target="_blank" rel="noreferrer" title="Открыть лист целиком">
            <img src={sheet.url} alt="Слева кадр референса, справа наш кадр на той же доле длины" loading="lazy" />
          </a>
          <figcaption>Слева — референс (REF), справа — наш рендер (OURS), строки на одной доле длины.</figcaption>
        </figure>
      ) : null}
    </div>
  );
}
