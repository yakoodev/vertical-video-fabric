/**
 * 🎞 Вкладка «Проверка»: готовый файл клипа (app/clip_qc.py — то же, что MCP `check_render`) и круги
 * независимого проверяющего (app/gauntlet.py, MCP `gauntlet_log`).
 *
 * Файл: ✗ брак / ! предупреждение / ✓ норма с числами — застывшее, одинаковые кадры, вспышка в 1 кадр,
 * чёрное, концовка, крючок, громкость, первый звук, тихое начало, «движение встало», требования площадок; лист
 * кадров с зонами интерфейса; что НЕ проверено. Ниже — «Как в референсе?» (RefCompareBlock) и круги проверяющего
 * с кадрами «до | после» у исправленных пунктов.
 * Время находок — секунды готового файла, «▶» перематывает превью на то же место клипа.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError } from "@/api/client";
import {
  CLIP_QC_LABELS,
  clipQcApi,
  type GauntletTable,
  type QcFinding,
  type QcResult,
} from "@/api/clipQc";
import { useToast } from "@/components/Toast";
import { RefCompareBlock } from "./RefCompareBlock";
import "@/styles/clip-qc.css";

type Props = {
  clipPlanId: number;
  /** Перемотать превью на секунду клипа (шкала клипа). */
  onSeek: (t: number) => void;
};

const STATUS_TITLES: Record<string, string> = {
  fail: "✗ — брак: до сдачи править",
  warn: "! — поправь или назови владельцу",
  ok: "✓ — замер в норме",
};
const GAUNTLET_STATUS: Record<string, string> = { fixed: "исправлено", partial: "частично", not_fixed: "не исправлено" };

const sec = (t: number) => `${t.toFixed(t < 10 ? 2 : 1)} с`;

function QcItem({ f, onSeek }: { f: QcFinding; onSeek: (t: number) => void }) {
  const seekT = typeof f.clip_t === "number" ? f.clip_t : f.t;
  return (
    <li className={`qc-item qc-${f.status}`}>
      <span className="qc-mark" title={STATUS_TITLES[f.status]}>
        {f.mark}
      </span>
      <span className="qc-text">
        <b>{CLIP_QC_LABELS[f.check] ?? f.check}</b> · {f.text}
      </span>
      {typeof f.t === "number" && typeof seekT === "number" ? (
        <span className="lint-meta">
          <button type="button" className="cut-when" title="Перейти к этому месту" onClick={() => onSeek(seekT)}>
            ▶ {sec(f.t)}
            {typeof f.until === "number" && f.until > f.t + 0.05 ? `–${sec(f.until)}` : ""}
          </button>
        </span>
      ) : null}
    </li>
  );
}

export function ClipQcSection({ clipPlanId, onSeek }: Props) {
  const toast = useToast();
  const [result, setResult] = useState<QcResult | null>(null);
  const [gauntlet, setGauntlet] = useState<GauntletTable | null>(null);
  const [busy, setBusy] = useState(false);
  const [showOk, setShowOk] = useState(false);

  const loadGauntlet = useCallback(() => {
    clipQcApi
      .gauntlet(clipPlanId)
      .then(setGauntlet)
      .catch(() => setGauntlet(null));
  }, [clipPlanId]);

  // Другой клип — своя последняя проверка и свои круги.
  useEffect(() => {
    let alive = true;
    setResult(null);
    setGauntlet(null);
    clipQcApi
      .last(clipPlanId)
      .then((res) => alive && setResult(res.result))
      .catch(() => undefined);
    loadGauntlet();
    return () => {
      alive = false;
    };
  }, [clipPlanId, loadGauntlet]);

  const run = async () => {
    setBusy(true);
    try {
      const res = await clipQcApi.run(clipPlanId);
      setResult(res);
      if (!res.counts.fail && !res.counts.warn) toast.success("Файл в норме");
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Не удалось проверить файл");
    } finally {
      setBusy(false);
    }
  };

  const shown = useMemo(
    () => (result?.findings ?? []).filter((f) => showOk || f.status !== "ok"),
    [result, showOk],
  );
  const sheetSrc = result?.sheet?.url
    ? `${result.sheet.url}${result.sheet.url.includes("?") ? "&" : "?"}t=${encodeURIComponent(result.checked_at ?? "")}`
    : null;

  return (
    <div className="qc-panel">
      <div className="lint-run">
        <button type="button" className="btn sm" disabled={busy} onClick={() => void run()}>
          {busy ? "Проверяю файл…" : result ? "Проверить файл снова" : "Проверить готовый файл"}
        </button>
      </div>

      {result ? (
        <>
          <div className="lint-summary">
            <span className="qc-counts">
              <span className="qc-count qc-fail" title={STATUS_TITLES.fail}>✗ {result.counts.fail}</span>
              <span className="qc-count qc-warn" title={STATUS_TITLES.warn}>! {result.counts.warn}</span>
              <span className="qc-count qc-ok" title={STATUS_TITLES.ok}>✓ {result.counts.ok}</span>
            </span>{" "}
            рендер #{result.render_clip_id} · {result.width}×{result.height}, {result.fps} к/с,{" "}
            {result.duration_sec.toFixed(1)} с
            {result.checked_at ? <> · {result.checked_at}</> : null}
            {result.render_stale ? <div className="cut-dim">⚠ {result.render_stale}</div> : null}
          </div>
          {shown.length ? (
            <ul className="qc-list">
              {shown.map((f, i) => (
                <QcItem key={`${f.check}-${i}`} f={f} onSeek={onSeek} />
              ))}
            </ul>
          ) : (
            <p className="cut-empty">Ни ✗, ни ! — замеры в норме.</p>
          )}
          <label className="lint-opt">
            <input type="checkbox" checked={showOk} onChange={(e) => setShowOk(e.target.checked)} />
            показать ✓ ({result.counts.ok})
          </label>

          <details className="qc-block">
            <summary>
              Площадки:{" "}
              {result.platforms.map((p) => (
                <span key={p.platform} className={`qc-plat qc-${p.status}`}>
                  {p.status === "ok" ? "✓" : p.status === "warn" ? "!" : "✗"} {p.name}
                </span>
              ))}
            </summary>
            <div className="qc-table-wrap">
              <table className="qc-table">
                <thead>
                  <tr>
                    <th />
                    {result.platforms.map((p) => (
                      <th key={p.platform}>{p.name}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {(result.platforms[0]?.rows ?? []).map((row, k) => (
                    <tr key={row.what}>
                      <th>{row.what}</th>
                      {result.platforms.map((p) => {
                        const cell = p.rows[k];
                        return (
                          <td key={p.platform} className={`qc-${cell.status}`} title={`нужно: ${cell.need}`}>
                            {cell.mark} {cell.value}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>

          {sheetSrc ? (
            <figure className="qc-sheet">
              <a href={sheetSrc} target="_blank" rel="noreferrer" title="Открыть лист целиком">
                <img src={sheetSrc} alt="Лист кадров с зонами интерфейса площадок" loading="lazy" />
              </a>
              <figcaption>
                {result.sheet?.tiles} кадров; красным — интерфейс площадок (кнопки справа, подпись снизу, шапка), рамки
                лиц: зелёная — свободно, оранжевая — под интерфейсом.
              </figcaption>
            </figure>
          ) : null}

          {result.not_checked.length ? (
            <details className="qc-block">
              <summary>Не проверено ({result.not_checked.length}) — это не «ок»</summary>
              <ul className="lint-skip">
                {result.not_checked.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ul>
            </details>
          ) : null}
        </>
      ) : (
        <p className="cut-empty">
          Последний готовый рендер по пикселям и звуку: застывшее дольше 0.6 с, больше 3 одинаковых кадров подряд,
          вспышка в один кадр, чёрные кадры, концовка 0.6–1.4 с и последний план ≤ 25 %, крючок в первые 3 с,
          первый звук не позже 1 с, тихое начало, часть кадра встала на 2 с, громкость около −14 LUFS и пик ≤ −1 dBTP,
          требования TikTok / Shorts / Reels, лист кадров с зонами интерфейса.
        </p>
      )}

      <RefCompareBlock clipPlanId={clipPlanId} />

      <div className="qc-gauntlet">
        <div className="qc-gauntlet-head">
          <span className="insp-section-title">Независимый проверяющий</span>
          <button type="button" className="btn sm ghost" onClick={loadGauntlet} title="Обновить таблицу кругов">
            ↻
          </button>
        </div>
        {gauntlet?.summary ? (
          <>
            <div className="lint-summary">
              Круг {gauntlet.summary.round} из {gauntlet.max_rounds} · <b>{gauntlet.summary.verdict}</b> · открыто{" "}
              {gauntlet.summary.open} (P0 {gauntlet.summary.open_p0}, P1 {gauntlet.summary.open_p1})
              {gauntlet.summary.regressions ? <> · регрессий {gauntlet.summary.regressions}</> : null} ·{" "}
              {gauntlet.summary.reviewer}
              {gauntlet.summary.round > gauntlet.max_rounds ? (
                <div className="cut-dim">⚠ больше {gauntlet.max_rounds} кругов — нести владельцу как есть</div>
              ) : null}
            </div>
            <div className="qc-table-wrap">
              <table className="qc-table qc-rounds">
                <thead>
                  <tr>
                    <th>Круг</th>
                    <th>Пункт</th>
                    <th>Важн.</th>
                    <th>Статус</th>
                  </tr>
                </thead>
                <tbody>
                  {gauntlet.rows.map((r, i) => (
                    <tr key={`${r.round}-${r.id}-${i}`} className={r.status === "fixed" ? "qc-done" : undefined}>
                      <td>{r.round}</td>
                      <td>
                        {r.t ? <span className="mono">{r.t} с · </span> : null}
                        {r.finding}
                        {r.regression ? <span className="qc-regress"> регрессия</span> : null}
                        {r.proof?.url ? (
                          <>
                            {" "}
                            <a className="qc-proof" href={r.proof.url} target="_blank" rel="noreferrer"
                              title={`Кадры до и после: рендер #${r.proof.before_render_id} и #${r.proof.after_render_id}`}>
                              до | после
                            </a>
                          </>
                        ) : null}
                      </td>
                      <td className={r.severity === "P0" ? "qc-fail" : r.severity === "P1" ? "qc-warn" : undefined}>
                        {r.severity}
                      </td>
                      <td>{r.status_label || GAUNTLET_STATUS[r.status]}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <p className="cut-empty">
            Кто монтировал, тот не судит: свежий проверяющий без контекста монтажа получает только рендер, бриф и
            референсы, сам режет листы кадров и меряет звук, а круги пишет в таблицу (MCP <code>gauntlet_log</code>).
            Не больше {gauntlet?.max_rounds ?? 3} кругов.
          </p>
        )}
      </div>
    </div>
  );
}
