import { Link } from "react-router-dom";
import { clipPlansApi } from "@/api/clipPlans";
import { qk } from "@/api/keys";
import { ApiError } from "@/api/client";
import { clipPath } from "@/lib/paths";
import { useWorkspacePrefs } from "@/lib/workspacePrefs";
import { type DraftsEditorSession } from "@/pages/workspace/editor/draftsEditorSession";
import { EditorLibrary } from "@/pages/workspace/editor/EditorLibrary";
import { EditorCenter } from "@/pages/workspace/editor/EditorCenter";
import { EditorTimeline } from "@/pages/workspace/editor/EditorTimeline";
import { EditorInspector } from "@/pages/workspace/editor/EditorInspector";
import { useVoiceEdit } from "@/pages/workspace/editor/voice/useVoiceEdit";
import { VoiceLog } from "@/pages/workspace/editor/voice/VoicePanel";
import { useAgentPointers } from "@/pages/workspace/editor/agentPointers";
import { useFrameMarks } from "@/pages/workspace/editor/frameMarks";
import { AiChangesButton } from "@/pages/workspace/editor/AiChangesPanel";
import { useTacks, useTakes } from "@/pages/workspace/editor/tacks";

/** Шапка редактора: назад к клипу или черновикам, название, шаг назад, ИИ-монтаж и режим Базовый/Про. */
export function EditorViewBar({ session }: { session: DraftsEditorSession }) {
  const { uiV2, prefs, updatePrefs } = useWorkspacePrefs();
  const {
    sourceId, qc, toast, stopPlayback, backToMoments, flushSettings, undoEdit, redoEdit, activePlan, setAiMontageOpen,
    setSettingsNonce, setAiGoal, moduleOn, source,
  } = session;
  return (
    <div className="ed-viewbar">
      {activePlan ? (
        <Link className="btn primary ed-back" to={clipPath(activePlan.id)} onClick={stopPlayback} title="На экран клипа: версии, описание, превью, публикация">
          <span className="ed-back-arrow" aria-hidden>←</span>
          К клипу
        </Link>
      ) : null}
      <button className="btn ed-back" onClick={backToMoments} title="Вернуться к списку черновиков">
        <span className="ed-back-arrow" aria-hidden>←</span>
        К черновикам
      </button>
      <div className="ed-crumb">
        <span className="ed-crumb-title">{activePlan?.title || (activePlan ? `Клип #${activePlan.id}` : "")}</span>
        <span className="ed-crumb-src muted">
          {source.display_name || source.original_filename || source.original_url || `Видео #${source.id}`}
        </span>
      </div>
      {uiV2 ? (
        <div className="ed-mode-seg" role="group" aria-label="Режим редактора монтажа">
          <button
            type="button"
            className={prefs.editorMode === "basic" ? "on" : ""}
            onClick={() => updatePrefs({ editorMode: "basic" })}
            title="Базовый режим: только главные вкладки, активные Про-настройки раскрываются сами"
          >
            Базовый
          </button>
          <button
            type="button"
            className={prefs.editorMode === "pro" ? "on" : ""}
            onClick={() => updatePrefs({ editorMode: "pro" })}
            title="Про-режим: все вкладки, слои, камера, проверка и привязка к долям"
          >
            Про
          </button>
        </div>
      ) : null}
      <button
        className="btn ed-undo-btn"
        disabled={!activePlan || undoEdit.isPending}
        onClick={() => activePlan && undoEdit.mutate(activePlan.id)}
        title="Шаг назад по последней правке клипа (Ctrl+Z): настройки, куски, субтитры, мемы"
      >
        {undoEdit.isPending ? "…" : "↩ Назад"}
      </button>
      <button
        className="btn ed-undo-btn"
        style={{ marginLeft: 0 }}
        disabled={!activePlan || redoEdit.isPending}
        onClick={() => activePlan && redoEdit.mutate(activePlan.id)}
        title="Вернуть отменённую правку (Ctrl+Shift+Z)"
      >
        {redoEdit.isPending ? "…" : "↪ Вперёд"}
      </button>
      {/* Что сделал ИИ (монтаж, голос, ассистент, агент по MCP) с точки возврата: принять, откатить всё или по одной. */}
      <AiChangesButton session={session} />
      {activePlan?.has_montage_backup ? (
        <button
          className="btn ed-undo-btn"
          onClick={async () => {
            try {
              await flushSettings();
              await clipPlansApi.aiMontageUndo(activePlan.id);
              toast.success("Откатил к версии до ИИ-монтажа");
              await qc.invalidateQueries({ queryKey: qk.source(sourceId) });
              setSettingsNonce((n) => n + 1);
            } catch (e) {
              toast.error(e instanceof ApiError ? e.message : "Не удалось откатить");
            }
          }}
          title="Вернуть клип к версии до ИИ-монтажа"
        >
          ↩ Откатить ИИ-монтаж
        </button>
      ) : null}
      {moduleOn("ai_montage") ? (
        <button
          className="btn ed-ai-btn"
          disabled={!activePlan}
          onClick={async () => {
            await flushSettings();
            setAiGoal("");
            setAiMontageOpen(true);
          }}
          title="ИИ перемонтирует клип: хук в начало, без пауз и воды, переход, обложка — с предпросмотром «было → стало»"
        >
          🤖 ИИ-монтаж
        </button>
      ) : null}
    </div>
  );
}

/** Экран редактора: библиотека, превью, инспектор и таймлайн. Состояние — в useDraftsEditorState. */
export function EditorScreen({ session }: { session: DraftsEditorSession }) {
  const { uiV2, prefs } = useWorkspacePrefs();
  const { libTab } = session;
  // 🎙 Голосовой монтаж: держи клавишу и говори — агент правит клип, его каретка и метки видны на таймлайне.
  const voice = useVoiceEdit(session);
  // «Показать агенту»: выделенное, момент, отрезок, область кадра — плашками в чат клипа.
  const pointers = useAgentPointers(session);
  const basicCls = uiV2 && prefs.editorMode === "basic" ? " ed--basic" : "";
  // «✎ Пометить»: цели 1A, 1B… на кадре с просьбами — ИИ-ассистенту в чат клипа.
  const marks = useFrameMarks(session);
  // Метки агента на таймлайне (вопросы с ответами) и дубли слоёв/кусков (T — следующий вариант).
  const tacks = useTacks(session);
  const takes = useTakes(session);
  return (
    <div className={`ed${libTab === "frame" ? " ed--wide-lib" : ""}${basicCls}`}>
      <EditorLibrary session={session} />

      <EditorCenter session={session} pointers={pointers} marks={marks} />

      <EditorInspector session={session} />

      <EditorTimeline session={session} voice={voice} pointers={pointers} tacks={tacks} takes={takes} />

      <VoiceLog voice={voice} />
    </div>
  );
}
