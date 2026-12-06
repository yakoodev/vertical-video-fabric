import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { ApiError } from "@/api/client";
import { navKeys } from "@/api/nav";
import { PROJECT_KINDS, projectsApi, type ProjectKind } from "@/api/projects";
import { qk } from "@/api/keys";
import { useToast } from "@/components/Toast";
import { projectPath } from "@/lib/paths";

/** «Новый проект» из боковой панели: название и вид, дальше — страница проекта. */
export function NewProjectDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ProjectKind>("stream_channel");
  const create = useMutation({
    mutationFn: () => projectsApi.create({ name: name.trim(), kind }),
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: qk.channelProjects });
      qc.invalidateQueries({ queryKey: navKeys.all });
      onClose();
      navigate(projectPath(p.id));
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось создать проект"),
  });
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal create-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Новый проект">
        <div className="pub-head">
          <h3>Новый проект</h3>
          <button className="pub-x" title="Закрыть" onClick={onClose}>
            ×
          </button>
        </div>
        <p className="muted" style={{ margin: "0 0 12px", fontSize: 13 }}>
          Проект — это канал или сериал: общие видео, стиль, герои, правила ИИ и статистика.
        </p>
        <label className="field">
          <span>Название</span>
          <input
            className="input"
            autoFocus
            placeholder="Например, канал или тема"
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && name.trim() && create.mutate()}
          />
        </label>
        <label className="field" style={{ marginTop: 10 }}>
          <span>Тип проекта</span>
          <select className="input" value={kind} onChange={(e) => setKind(e.target.value as ProjectKind)}>
            {PROJECT_KINDS.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
          <small className="muted" style={{ fontSize: 12, marginTop: 4, display: "block" }}>
            {({
              stream_channel: "Нарезка стримов и записей, вопросы зрителей, субтитры и автопилот.",
              series: "Эпизоды, фильмы или аниме — нарезка, AMV и общий контекст серий.",
              ai_video: "Ролики с нуля через ИИ: сценарий, персонажи, раскадровка и видео-генерация.",
              explainer: "Обучающие ролики с маскотом, темами канала и расписанием.",
              stories: "Истории с рассказчиком, озвучкой и картинками на каждую фразу.",
              series3d: "3D-серии в Blender с персонажами, камерой и сценами.",
              promo: "Промо приложения с записью экрана телефона и текстовыми блоками.",
              other: "Свободный формат: любые записи, клипы и файлы без ограничений.",
            } as Record<string, string>)[kind] ?? "Определяет подсказки и стартовый набор вкладок проекта (можно сменить позже)."}
          </small>
        </label>
        <div style={{ marginTop: 14 }}>
          <button className="btn primary" disabled={!name.trim() || create.isPending} onClick={() => create.mutate()}>
            Создать проект
          </button>
        </div>
      </div>
    </div>
  );
}
