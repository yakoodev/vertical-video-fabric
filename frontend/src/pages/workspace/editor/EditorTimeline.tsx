import { clipPlansApi } from "@/api/clipPlans";
import { clipAccent, frameSize } from "@/motion";
import { useWorkspacePrefs } from "@/lib/workspacePrefs";
import { ClipTimeline } from "@/pages/workspace/ClipTimeline";
import { formatDuration } from "@/components/ui";
import { type DraftsEditorSession } from "@/pages/workspace/editor/draftsEditorSession";
import { type VoiceEdit } from "@/pages/workspace/editor/voice/useVoiceEdit";
import { VoiceTimelineOverlay } from "@/pages/workspace/editor/voice/VoiceTimelineOverlay";
import { VoiceBar } from "@/pages/workspace/editor/voice/VoicePanel";
import { PointerTimelineBand, type AgentPointers } from "@/pages/workspace/editor/agentPointers";
import { useAgentGuard } from "@/pages/workspace/editor/useAgentGuard";
import { TackTimelineBand, TacksButton, TakesBar, type TacksState, type TakesState } from "@/pages/workspace/editor/tacks";

/** Низ редактора: заголовок клипа и таймлайн. */
export function EditorTimeline({
  session,
  voice,
  pointers,
  tacks,
  takes,
}: {
  session: DraftsEditorSession;
  voice?: VoiceEdit;
  pointers?: AgentPointers;
  /** Метки агента на таймлайне (вопросы владельцу) и дубли слоёв/кусков — editor/tacks.tsx. */
  tacks?: TacksState;
  takes?: TakesState;
}) {
  const { uiV2, prefs, updatePrefs } = useWorkspacePrefs();
  const {
    toast, videoRef, subLinesRef, sourceMissing, assetsQuery, planWave, snapBeats, commit,
    setPlanFlag, activePlan, tlSelected, setTlSelected, subLines, setSubLines, setSelectedSeg, inserts, setInserts,
    layers, setLayers, camera, setCamera, backdrop, mute, setMute, audioEdit, setAudioEdit, aspect, snapMode,
    setSnapMode, source, isCanvas, seekClipTime, splitAtClip, deleteSelected, dropLayersAt, selectOnTimeline,
    planDur, placeVideoMeme, montageClockRef,
  } = session;
  // 🔒 Замки дорожек для агентов (app/human_edits.py); здесь же следим за ревизией клипа — инспектор берёт тот же кэш.
  const agentGuard = useAgentGuard(activePlan?.id, { watch: true });
  const isBasic = uiV2 && prefs.editorMode === "basic";

  return (
    <div className="panel editor-timeline ed-bottom">
        <div className="ed-tl-head">
          <strong>{activePlan ? activePlan.title || `Клип #${activePlan.id}` : ""}</strong>
          <span className="muted mono">
            {activePlan ? `${formatDuration(planDur(activePlan))} · ${activePlan.segments.length} сегм.` : ""}
          </span>
          {voice ? <VoiceBar voice={voice} playhead={session.clipTimeExact} /> : null}
          {takes && activePlan ? <TakesBar takes={takes} /> : null}
          {tacks ? <TacksButton tacks={tacks} /> : null}
          {activePlan ? (
            <button
              className={`mo-act${activePlan.favorite ? " fav" : ""}`}
              title={activePlan.favorite ? "Убрать из избранного" : "В избранное"}
              onClick={() => setPlanFlag(activePlan.id, { favorite: !activePlan.favorite })}
            >
              {activePlan.favorite ? "★" : "☆"}
            </button>
          ) : null}
          {activePlan && !isBasic ? (
            <span className="ed-snap">
              <select
                className="input"
                value={snapMode}
                disabled={snapBeats.isPending}
                onChange={(e) => setSnapMode(e.target.value as "beat" | "downbeat" | "joins")}
                title="Что ставить на доли"
              >
                <option value="beat">слои, ключи, камера → доли</option>
                <option value="downbeat">… → сильные доли</option>
                <option value="joins">+ склейки кусков → доли</option>
              </select>
              <button
                className="btn sm"
                disabled={snapBeats.isPending}
                onClick={() => snapBeats.mutate({ planId: activePlan.id, mode: snapMode })}
                title="Начала слоёв, ключевые кадры и наезды камеры (и склейки — в третьем режиме) — на ближайшую долю музыки клипа, если до неё ≤ 0.15 с. Сетка — трек «Музыка», без него — доли звука клипа. Субтитры и чат не двигаются. Отмена — «↩ Шаг назад»"
              >
                {snapBeats.isPending ? "…" : "♪ К долям"}
              </button>
            </span>
          ) : activePlan && isBasic ? (
            <button
              type="button"
              className="btn ghost sm ed-tl-pro-btn"
              onClick={() => updatePrefs({ editorMode: "pro" })}
              title="Показать привязку к долям и расширенные дорожки"
            >
              ♪ К долям (Про)
            </button>
          ) : null}
        </div>
        <ClipTimeline
          sourceId={source.id}
          noFrames={sourceMissing}
          overlay={(pps, dur) => (
            <>
              {voice ? <VoiceTimelineOverlay voice={voice} pps={pps} duration={dur} /> : null}
              {pointers ? <PointerTimelineBand pointers={pointers} pps={pps} duration={dur} /> : null}
              {tacks ? <TackTimelineBand tacks={tacks} pps={pps} duration={dur} /> : null}
            </>
          )}
          agentLocks={activePlan ? agentGuard.guard.locks.tracks : undefined}
          onToggleAgentLock={(track, locked) => void agentGuard.setLock({ track }, locked)}
          takeBadges={takes?.badges}
          onTakeStep={takes ? (key, dir) => takes.step(key, dir) : undefined}
          canvas={isCanvas ? { bg: backdrop, accent: clipAccent(layers), tileAspect: frameSize(aspect).w / frameSize(aspect).h } : null}
          peaks={planWave.data?.peaks}
          pieces={activePlan?.segments ?? []}
          inserts={inserts}
          subLines={subLines}
          assets={assetsQuery.data ?? []}
          videoRef={videoRef}
          clockRef={montageClockRef}
          selected={tlSelected}
          onSelect={(sel) => {
            selectOnTimeline(sel);
            if (sel?.kind === "piece") {
              const seg = activePlan?.segments[sel.index];
              if (seg) setSelectedSeg(seg.id);
            }
          }}
          onSeekClip={(t) => seekClipTime(t, false)}
          onPieceCommit={(id, s, e) => commit.mutate({ id, s, e })}
          onSplitAt={splitAtClip}
          onDeleteSelected={deleteSelected}
          onInsertsChange={setInserts}
          layers={layers}
          camera={camera}
          onLayersChange={setLayers}
          onCameraChange={setCamera}
          onDropLayers={(payload, at, track) => dropLayersAt(payload, at, track)}
          mute={mute}
          onMuteChange={setMute}
          audioEdit={audioEdit}
          onAudioEditChange={setAudioEdit}
          onSubLinesChange={(next) => {
            setSubLines(next);
            subLinesRef.current = next;
            if (activePlan) void clipPlansApi.saveSubtitles(activePlan.id, next).catch(() => undefined);
          }}
          onDropVideoMeme={(memeId, mode, at) => placeVideoMeme(memeId, mode, at)}
          onDropAsset={(assetId, at) => {
            const asset = assetsQuery.data?.find((a) => a.id === assetId);
            setInserts((prev) => [
              ...prev,
              {
                asset_id: assetId,
                at,
                duration: Math.min(4, Math.max(1, asset?.duration_sec || 1.5)),
                mode: asset?.kind === "audio" ? "sound" : "full",
                volume: 1,
                duck: asset?.kind !== "audio",
              },
            ]);
            setTlSelected({ kind: "insert", index: inserts.length });
            toast.success(`«${asset?.label ?? "файл"}» на ${formatDuration(at)} — тяните блок, чтобы подвинуть`);
          }}
        />
    </div>
  );
}
