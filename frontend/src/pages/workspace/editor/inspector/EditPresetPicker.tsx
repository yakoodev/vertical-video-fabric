import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { editPresetsApi, type EditPreset } from "@/api/editPresets";
import { qk } from "@/api/keys";
import { useToast } from "@/components/Toast";
import { type DraftsEditorSession } from "@/pages/workspace/editor/draftsEditorSession";

const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);
const presetsQuery = { queryKey: ["edit-presets"], queryFn: editPresetsApi.list, staleTime: Infinity } as const;

function PresetNote({ preset }: { preset: EditPreset }) {
  const p = preset;
  return (
    <details className="ed-quick-note">
      <summary>{p.summary}</summary>
      <p>
        <b>Длина:</b> {p.length.min_sec}–{p.length.max_sec} с · <b>паузы</b> длиннее {p.pauses.min_pause} с
        {p.fillers.remove ? ", паразиты" : ""} · <b>субтитры</b> {p.subtitles.on ? `«${p.subtitles.profile}»` : "нет"} ·{" "}
        <b>наезды</b> {p.zooms.punch_in ? `×${p.zooms.scale}` : "нет"} · <b>графика</b> до {p.graphics.max_per_10s} на 10 с ·{" "}
        <b>музыка</b> {p.music.on ? "да" : "нет"}
      </p>
      <p style={{ whiteSpace: "pre-line" }}>{p.rules}</p>
    </details>
  );
}

/** Пресет монтажа клипа (app/edit_presets.py): манера одним выбором — образ, субтитры, музыка; паузы и правила
 * берут вырезы, автофокус и ИИ-монтаж. */
export function EditPresetPicker({ session }: { session: DraftsEditorSession }) {
  const { activePlan, flushSettings, qc, sourceId, setSettingsNonce, toast } = session;
  const presets = useQuery(presetsQuery);
  const choice = useQuery({
    queryKey: ["edit-preset", activePlan?.id],
    queryFn: () => editPresetsApi.clip(activePlan!.id),
    enabled: !!activePlan,
  });
  const own = (activePlan?.render_settings as { edit_preset?: { id?: string } } | undefined)?.edit_preset?.id ?? "";
  const [pick, setPick] = useState("");
  const chosen = pick || own || choice.data?.project || presets.data?.[0]?.id || "";
  const preset = presets.data?.find((p) => p.id === chosen);
  const apply = useMutation({
    mutationFn: async (id: string) => {
      await flushSettings();
      return editPresetsApi.apply(activePlan!.id, id);
    },
    onSuccess: async (r) => {
      const note = r.warnings.length ? ` · ${r.warnings[0]}` : "";
      toast.success(`Монтаж «${r.preset.short}»: ${r.changes.join(", ") || "без изменений"}${note} — Ctrl+Z откатит`);
      await qc.invalidateQueries({ queryKey: qk.source(sourceId) });
      await qc.invalidateQueries({ queryKey: ["edit-preset", activePlan?.id] });
      setSettingsNonce((n) => n + 1);
    },
    onError: (e) => toast.error(errText(e, "Пресет монтажа не применился")),
  });
  if (!presets.data?.length) return null;
  const label = (p: EditPreset) =>
    p.id === own ? `✓ ${p.name}` : p.id === choice.data?.project ? `${p.name} (проект)` : p.name;
  return (
    <>
      <div className="ed-quick-row">
        <select
          className="input"
          style={{ flex: "1 1 120px", minWidth: 0 }}
          value={chosen}
          onChange={(e) => setPick(e.target.value)}
          title="Манера монтажа: паузы, паразиты, длина, субтитры, наезды, музыка и графика одним выбором"
        >
          {presets.data.map((p) => (
            <option key={p.id} value={p.id}>
              {label(p)}
            </option>
          ))}
        </select>
        <button
          className="btn sm"
          disabled={!activePlan || !chosen || apply.isPending}
          onClick={() => chosen && apply.mutate(chosen)}
          title="Ставит образ, субтитры и музыку пресета; вырезы, автофокус и ИИ-монтаж берут его паузы и правила. Ctrl+Z откатит."
        >
          {apply.isPending ? "Применяю…" : "Монтаж так"}
        </button>
      </div>
      {preset ? <PresetNote preset={preset} /> : null}
    </>
  );
}

/** Пресет монтажа проекта: клипы без своего берут его (вырезы, автофокус, ИИ-монтаж). */
export function ProjectEditPresetPicker({ projectId }: { projectId: number }) {
  const qc = useQueryClient();
  const toast = useToast();
  const presets = useQuery(presetsQuery);
  const current = useQuery({
    queryKey: ["project-edit-preset", projectId],
    queryFn: () => editPresetsApi.project(projectId),
  });
  const save = useMutation({
    mutationFn: (id: string | null) => editPresetsApi.setProject(projectId, id),
    onSuccess: (r) => {
      toast.success(r.preset ? "Манера монтажа проекта выбрана" : "Манера монтажа проекта снята");
      void qc.invalidateQueries({ queryKey: ["project-edit-preset", projectId] });
    },
    onError: (e) => toast.error(errText(e, "Не удалось выбрать манеру монтажа")),
  });
  const chosen = presets.data?.find((p) => p.id === current.data?.preset);
  return (
    <div className="sty-project">
      <label className="field">
        <span>Манера монтажа</span>
        <select
          className="input"
          value={current.data?.preset ?? ""}
          disabled={save.isPending || !presets.data}
          onChange={(e) => save.mutate(e.target.value || null)}
        >
          <option value="">— не выбрана —</option>
          {(presets.data ?? []).map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      {chosen ? <PresetNote preset={chosen} /> : null}
      <p className="muted sty-project-hint">
        Клипы проекта без своей манеры берут эту: вырезы пауз, пресет кадра и правила для ИИ-монтажа. Образ и субтитры
        клипу ставит кнопка «Монтаж так» в настройках клипа.
      </p>
    </div>
  );
}
