// ИИ-видео: настройки против артефактов (app/aivideo_options.py) — хвост перед сцепкой, дубли, якорь, склейка.
import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { aivApi, type AntiArtifact, type Overview } from "@/api/aivideo";
import { useToast } from "@/components/Toast";
import { errText, useInvalidate } from "./shared";

const DEFAULTS: AntiArtifact = {
  tail_cut_sec: 0.7,
  takes: 1,
  takes_mode: "fixed",
  take_threshold: 7,
  film_anchor: true,
  cut_by_default: true,
  face_min_px: 60,
};

/** Сами настройки бесплатны: деньги за дубли и повороты видны в оценке этапа и в карточке владельцу. */
export function AntiArtifactPanel({ o, compact }: { o: Overview; compact?: boolean }) {
  const toast = useToast();
  const invalidate = useInvalidate(o.project.id);
  const current = o.style.antiartifact ?? DEFAULTS;
  const [d, setD] = useState<AntiArtifact>(current);
  useEffect(() => setD(o.style.antiartifact ?? DEFAULTS), [o.style.antiartifact]);
  const save = useMutation({
    mutationFn: () => aivApi.updateAntiArtifact(o.project.id, d),
    onSuccess: () => {
      toast.success("Настройки сохранены — действуют на новые запуски");
      invalidate();
    },
    onError: (e) => toast.error(errText(e, "Не сохранено")),
  });
  const takesValue = d.takes_mode === "rescue" ? "rescue" : String(d.takes);
  const body = (
    <>
      <div className="series-row">
        <label className="field">
          <span>Дубли видео плана</span>
          <select
            className="input"
            value={takesValue}
            onChange={(e) =>
              setD(e.target.value === "rescue" ? { ...d, takes_mode: "rescue", takes: 1 } : { ...d, takes_mode: "fixed", takes: Number(e.target.value) })
            }
          >
            <option value="1">1 дубль</option>
            <option value="2">2 дубля (советую)</option>
            <option value="3">3 дубля</option>
            <option value="rescue">второй — только если первый ниже порога</option>
          </select>
        </label>
        <label className="field" title="Ниже — дубль слабый: запасной снимается, на раскадровке «переснять»">
          <span>Порог оценки</span>
          <input className="input aiv-num" type="number" min={0} max={10} step={0.5} value={d.take_threshold}
                 onChange={(e) => setD({ ...d, take_threshold: Number(e.target.value) })} />
        </label>
        <label className="field" title="Старт продолжения — кадр за столько секунд до конца видео прошлого плана; в сборке хвост срезается">
          <span>Хвост перед сцепкой, с</span>
          <input className="input aiv-num" type="number" min={0} max={1.5} step={0.1} value={d.tail_cut_sec}
                 onChange={(e) => setD({ ...d, tail_cut_sec: Number(e.target.value) })} />
        </label>
        <label className="field" title="Лица главных героев не мельче — иначе выходят пластиком">
          <span>Лицо не мельче, px</span>
          <input className="input aiv-num" type="number" min={20} max={200} step={5} value={d.face_min_px}
                 onChange={(e) => setD({ ...d, face_min_px: Number(e.target.value) })} />
        </label>
      </div>
      <div className="series-row">
        <label className="aiv-check" title="Новый план рисуется свежим кадром из листа персонажа и плиты; сцепка с прошлым — только для непрерывного действия">
          <input type="checkbox" checked={d.cut_by_default} onChange={(e) => setD({ ...d, cut_by_default: e.target.checked })} /> новый план —
          склейка (свежий кадр)
        </label>
        <label className="aiv-check" title="Первый кадр сцены — референс продолжений: тот же человек, одежда, место, кадр и цвет (не при больших движениях камеры)">
          <input type="checkbox" checked={d.film_anchor} onChange={(e) => setD({ ...d, film_anchor: e.target.checked })} /> якорь: первый
          кадр сцены
        </label>
        <button className="btn sm" disabled={save.isPending} onClick={() => save.mutate()}>
          Сохранить
        </button>
      </div>
      <span className="muted">
        Дубли и запасные дубли входят в оценку этапа «Видео» и в карточку — без «Разрешить» ничего не снимается. Готовые кадры и видео
        не переделываются.
      </span>
    </>
  );
  if (compact) {
    return (
      <details className="aiv-more">
        <summary>
          Против артефактов: {d.takes_mode === "rescue" ? "запасной дубль" : `${d.takes} дубл${d.takes === 1 ? "ь" : "я"}`} · хвост{" "}
          {String(d.tail_cut_sec).replace(".", ",")} с · порог {d.take_threshold}
        </summary>
        {body}
      </details>
    );
  }
  return (
    <section className="panel series-panel">
      <div className="series-panel-head">
        <h3>Против артефактов</h3>
      </div>
      {body}
    </section>
  );
}
