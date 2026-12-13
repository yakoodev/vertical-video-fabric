import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { keyLabel, voiceEditApi } from "@/api/voiceEdit";
import { useToast } from "@/components/Toast";
import "@/styles/voice-edit.css";

// Клавиши монтажки, которые заняты самой монтажкой (useEditorShortcuts, buildDraftsEditorSession): по коду.
const BUILTIN: { keys: string; what: string; codes?: string[] }[] = [
  { keys: "Ctrl+Z", what: "Шаг назад (и голосовая команда целиком)" },
  { keys: "Ctrl+Shift+Z / Ctrl+Y", what: "Шаг вперёд" },
  { keys: "Пробел", what: "Играть / пауза монтажа", codes: ["Space"] },
  { keys: "S", what: "Разрезать кусок по курсору", codes: ["KeyS"] },
  { keys: "Del / Backspace", what: "Удалить выбранный блок", codes: ["Delete", "Backspace"] },
  { keys: "← / →", what: "Кадр назад / вперёд (Shift — секунда)", codes: ["ArrowLeft", "ArrowRight"] },
  { keys: "Home", what: "В начало клипа", codes: ["Home"] },
  { keys: "F", what: "В избранное", codes: ["KeyF"] },
  { keys: "Esc", what: "Назад к черновикам", codes: ["Escape"] },
  { keys: "Ctrl+D", what: "Копия выделенного слоя" },
  { keys: "Ctrl+C / Ctrl+V", what: "Слой в буфер и обратно" },
  { keys: "Alt+стрелки", what: "Подвинуть выделенный слой" },
  { keys: "T / Shift+T", what: "Следующий / предыдущий дубль выделенного блока", codes: ["KeyT"] },
];
const TAKEN = new Set(BUILTIN.flatMap((b) => b.codes ?? []));

/** Горячие клавиши монтажки. Голос — держать и говорить; клавиша по коду, раскладка не важна. */
export function HotkeysSettings() {
  const qc = useQueryClient();
  const toast = useToast();
  const hotkeys = useQuery({ queryKey: ["editor-hotkeys"], queryFn: voiceEditApi.hotkeys });
  const [capturing, setCapturing] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (keys: Record<string, string>) => voiceEditApi.saveHotkeys(keys),
    onSuccess: (data) => {
      qc.setQueryData(["editor-hotkeys"], data);
      toast.success("Клавиши сохранены — монтажка подхватит их сразу");
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не сохранилось"),
  });

  useEffect(() => {
    if (!capturing) return;
    const onKey = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.code === "Escape") {
        setCapturing(null);
        return;
      }
      if (TAKEN.has(e.code)) {
        toast.error(`«${keyLabel(e.code)}» уже занята монтажкой — выбери другую`);
        return;
      }
      const action = capturing;
      setCapturing(null);
      save.mutate({ [action]: e.code });
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [capturing]); // eslint-disable-line react-hooks/exhaustive-deps

  const data = hotkeys.data;
  return (
    <div style={{ display: "grid", gap: 16, maxWidth: 720 }}>
      <div className="panel" style={{ display: "grid", gap: 12 }}>
        <strong>Горячие клавиши монтажки</strong>
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          Клавиша запоминается по коду, а не по букве: «ё» и «`» — одна и та же клавиша в любой раскладке.
        </p>
        {data
          ? Object.entries(data.actions).map(([action, title]) => (
              <div key={action} className="hk-row">
                <span>{title}</span>
                <kbd className="hk-key">{capturing === action ? "нажми клавишу…" : keyLabel(data.keys[action])}</kbd>
                <button className="btn sm" disabled={save.isPending} onClick={() => setCapturing(action)}>
                  {capturing === action ? "Esc — отмена" : "Назначить"}
                </button>
                {data.keys[action] !== data.defaults[action] ? (
                  <button className="btn ghost sm" onClick={() => save.mutate({ [action]: data.defaults[action] })}>
                    Как было ({keyLabel(data.defaults[action])})
                  </button>
                ) : null}
              </div>
            ))
          : <span className="muted">Загружаю…</span>}
      </div>
      <div className="panel" style={{ display: "grid", gap: 8 }}>
        <strong>Уже заняты монтажкой</strong>
        {BUILTIN.map((b) => (
          <div key={b.keys} className="hk-row hk-row--fixed">
            <kbd className="hk-key">{b.keys}</kbd>
            <span className="muted">{b.what}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
