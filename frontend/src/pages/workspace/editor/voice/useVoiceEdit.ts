import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { qk } from "@/api/keys";
import {
  type TimelineMarker,
  type VoiceClipView,
  type VoiceContext,
  type VoiceEvent,
  voiceEditApi,
} from "@/api/voiceEdit";
import { frameMarksKey } from "@/api/frameMarks";
import { tacksKey } from "@/api/tacks";
import { clipEditorPath } from "@/lib/paths";
import { type DraftsEditorSession } from "@/pages/workspace/editor/draftsEditorSession";

export type VoicePhase = "idle" | "recording" | "sending" | "working";
export interface AgentCursor {
  t: number;
  label: string;
  live: boolean;
}

const EVENT_TYPES = ["command", "cursor", "step", "changed", "markers", "confirm", "open_clip", "clip_deleted", "assets", "frame_marks", "tacks"];
const MIN_HOLD_MS = 280;
const STREAM_IDLE_MS = 60_000; // микрофон держим открытым минуту после команды: следующая начнётся без задержки
const CURSOR_FADE_MS = 6000;

type SpeechRec = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
};

type Rec = { recorder?: MediaRecorder; speech?: SpeechRec; chunks: Blob[]; started: number; text: string };

function speechRecognition(): (new () => SpeechRec) | null {
  const w = window as unknown as { SpeechRecognition?: new () => SpeechRec; webkitSpeechRecognition?: new () => SpeechRec };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

function typing(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return Boolean(el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName)));
}

/**
 * Голосовой монтаж в монтажке: держи клавишу — запись (MediaRecorder или распознавание браузера), отпустил — команда
 * с контекстом (каретка, выделенный слой, метки) уходит на сервер. Поток событий (SSE) двигает каретку агента,
 * пишет журнал и перечитывает клип после каждой правки.
 */
export function useVoiceEdit(session: DraftsEditorSession) {
  const { activePlan, flushSettings, qc, sourceId, setSettingsNonce, clipTimeExact, tlSelected, layers, toast, navigate, backToMoments } =
    session;
  // Правка мимо голосовой команды (ИИ-ассистент чата, агент по MCP) — перечитать клип, не затирая свою несохранённую правку.
  const reloadExternalRef = useRef(session.reloadExternal);
  reloadExternalRef.current = session.reloadExternal;
  const clipId = activePlan?.id ?? null;
  const view = useQuery({
    queryKey: ["voice-edit", clipId],
    queryFn: () => voiceEditApi.clip(clipId as number),
    enabled: clipId != null,
    staleTime: 5_000,
  });
  const hotkeys = useQuery({ queryKey: ["editor-hotkeys"], queryFn: voiceEditApi.hotkeys, staleTime: 60_000 });
  const pttCode = hotkeys.data?.keys.voice_ptt ?? "Backquote";
  const [phase, setPhase] = useState<VoicePhase>("idle");
  const [heard, setHeard] = useState("");
  const [cursor, setCursor] = useState<AgentCursor | null>(null);
  const [logOpen, setLogOpen] = useState(false);
  const [error, setError] = useState("");
  const recRef = useRef<Rec | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const streamTimer = useRef<number | undefined>(undefined);
  const reloadTimer = useRef<number | undefined>(undefined);
  const fadeTimer = useRef<number | undefined>(undefined);
  const live = useRef({ clipId, pttCode, phase });
  live.current = { clipId, pttCode, phase };

  const markers: TimelineMarker[] = view.data?.markers ?? [];
  const asr = view.data?.settings.asr ?? "whisper";

  const refreshView = useCallback(() => {
    if (clipId != null) void qc.invalidateQueries({ queryKey: ["voice-edit", clipId] });
  }, [qc, clipId]);

  // Клип поменял агент: перечитать таймлайн (как после «Шаг назад»), пачкой — правки идут подряд.
  const reloadClip = useCallback(() => {
    window.clearTimeout(reloadTimer.current);
    reloadTimer.current = window.setTimeout(async () => {
      await qc.invalidateQueries({ queryKey: qk.source(sourceId) });
      await qc.invalidateQueries({ queryKey: ["plan-subtitles"] });
      setSettingsNonce((n) => n + 1);
    }, 250);
  }, [qc, sourceId, setSettingsNonce]);

  useEffect(() => {
    const c = view.data?.cursor;
    if (c && c.t != null && !cursor) setCursor({ t: c.t, label: c.label ?? "", live: false });
  }, [view.data?.cursor]); // eslint-disable-line react-hooks/exhaustive-deps

  // Локальный Whisper: модель грузится заранее, пока владелец ещё не нажал клавишу (сервер выгрузит её после простоя).
  const warmedAt = useRef(0);
  const warm = useCallback(() => {
    if (asr !== "whisper" || Date.now() - warmedAt.current < 60_000) return;
    warmedAt.current = Date.now();
    void voiceEditApi.warm().catch(() => undefined);
  }, [asr]);
  const warmRef = useRef(warm);
  warmRef.current = warm;
  useEffect(() => {
    if (clipId != null && view.data) warm();
  }, [clipId, view.data?.settings.asr]); // eslint-disable-line react-hooks/exhaustive-deps

  // Поток событий клипа.
  useEffect(() => {
    if (clipId == null) return;
    const es = new EventSource(`/api/voice-edit/clips/${clipId}/stream`);
    const onEvent = (raw: MessageEvent) => {
      let ev: VoiceEvent;
      try {
        ev = JSON.parse(raw.data) as VoiceEvent;
      } catch {
        return;
      }
      if (ev.type === "cursor" && ev.t != null) {
        window.clearTimeout(fadeTimer.current);
        setCursor({ t: ev.t, label: ev.label ?? "", live: true });
      } else if (ev.type === "changed") {
        if (ev.by && !ev.command_id) void reloadExternalRef.current();
        else reloadClip();
      } else if (ev.type === "frame_marks") {
        // Пометки на кадре сохранили или агент отметил цели сделанными — список пометок перечитывается.
        void qc.invalidateQueries({ queryKey: frameMarksKey(clipId) });
      } else if (ev.type === "tacks") {
        // Агент поставил метку или ответил в ней — метки на таймлайне перечитываются.
        void qc.invalidateQueries({ queryKey: tacksKey(clipId) });
      } else if (ev.type === "assets") {
        // Новый файл в библиотеке (агент сгенерировал, скачал, загрузили) — полки и списки монтажки видят его сразу.
        void qc.invalidateQueries({ queryKey: qk.montageAssets });
      } else if (ev.type === "markers" || ev.type === "step" || ev.type === "confirm") {
        refreshView();
      } else if (ev.type === "command") {
        refreshView();
        if (ev.status === "running" || ev.status === "pending" || ev.status === "taken") {
          setPhase("working");
          setLogOpen(true); // агент взялся за команду — журнал сам открывается, видно, что он делает
        }
        else {
          setPhase("idle");
          if (ev.reply) toast.push(`🎙 ${ev.reply}`, ev.status === "failed" ? "error" : "info", `voice-${ev.command_id}`);
          window.clearTimeout(fadeTimer.current);
          fadeTimer.current = window.setTimeout(() => setCursor((c) => (c ? { ...c, live: false } : c)), CURSOR_FADE_MS);
        }
      } else if (ev.type === "open_clip" && ev.target) {
        void api
          .get<{ source: { id: number } }>(`/api/clip-plans/${ev.target}/spec`)
          .then((spec) => navigate(clipEditorPath(spec.source.id, ev.target as number)))
          .catch(() => toast.error(`Клип #${ev.target} не открылся`));
      } else if (ev.type === "clip_deleted") {
        toast.push("Клип удалён голосовой командой", "info");
        backToMoments();
      }
    };
    EVENT_TYPES.forEach((t) => es.addEventListener(t, onEvent as EventListener));
    return () => es.close();
  }, [clipId]); // eslint-disable-line react-hooks/exhaustive-deps

  const context = (): VoiceContext => {
    const layer = tlSelected?.kind === "layer" ? layers.find((l) => l.id === tlSelected.id) : undefined;
    const props = (layer as { props?: { text?: string } } | undefined)?.props;
    return {
      playhead: Number(clipTimeExact().toFixed(2)),
      selected_layer: layer
        ? { id: layer.id, type: layer.type, start: layer.start, end: layer.end, track: layer.track ?? 0, text: props?.text }
        : null,
      selection: tlSelected,
      markers: markers.map((m, i) => ({ n: i + 1, t: m.t, label: m.label, author: m.author })),
    };
  };

  const sendText = async (text: string) => {
    if (clipId == null || !text.trim()) return;
    setPhase("sending");
    setError("");
    setHeard(text.trim());
    try {
      await flushSettings(); // правки панели — на сервер до команды, иначе автосохранение затрёт правку агента
      const r = await voiceEditApi.sendText(clipId, text.trim(), context());
      // Ответ «готово» мог уже прийти потоком событий: тогда фаза уже idle, «работает» не возвращаем.
      setPhase((p) => (r.command && p === "sending" && !["done", "failed", "undone"].includes(r.command.status) ? "working" : p === "sending" ? "idle" : p));
      if (r.command.reply && r.command.status === "done") toast.push(`🎙 ${r.command.reply}`, "info", `voice-${r.command.id}`);
      refreshView();
    } catch (e) {
      setPhase("idle");
      setError(e instanceof ApiError ? e.message : "Команда не ушла");
    }
  };

  const sendAudio = async (blob: Blob) => {
    if (clipId == null) return;
    setPhase("sending");
    setError("");
    try {
      await flushSettings();
      const r = await voiceEditApi.sendAudio(clipId, blob, context());
      setHeard(r.text || "");
      if (!r.command) {
        setPhase("idle");
        setError("Не расслышал — держи клавишу и говори");
        return;
      }
      // Ответ «готово» мог уже прийти потоком событий: тогда фаза уже idle, «работает» не возвращаем.
      setPhase((p) => (r.command && p === "sending" && !["done", "failed", "undone"].includes(r.command.status) ? "working" : p === "sending" ? "idle" : p));
      if (r.command.reply && r.command.status === "done") toast.push(`🎙 ${r.command.reply}`, "info", `voice-${r.command.id}`);
      refreshView();
    } catch (e) {
      setPhase("idle");
      setError(e instanceof ApiError ? e.message : "Команда не ушла");
    }
  };

  const releaseStreamLater = () => {
    window.clearTimeout(streamTimer.current);
    streamTimer.current = window.setTimeout(() => {
      streamRef.current?.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }, STREAM_IDLE_MS);
  };

  const start = async () => {
    if (recRef.current || clipId == null) return;
    setError("");
    setHeard("");
    const SR = asr === "browser" ? speechRecognition() : null;
    const rec: Rec = { chunks: [], started: performance.now(), text: "" };
    recRef.current = rec;
    setPhase("recording");
    if (SR) {
      const speech = new SR();
      speech.lang = "ru-RU";
      speech.interimResults = true;
      speech.continuous = true;
      speech.onresult = (e) => {
        rec.text = Array.from(e.results).map((r) => r[0]?.transcript ?? "").join(" ").trim();
        setHeard(rec.text);
      };
      rec.speech = speech;
      speech.start();
      return;
    }
    try {
      window.clearTimeout(streamTimer.current);
      const stream = streamRef.current ?? (await navigator.mediaDevices.getUserMedia({ audio: true }));
      streamRef.current = stream;
      if (recRef.current !== rec) return; // отпустили, пока браузер спрашивал микрофон
      const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"].find((m) =>
        MediaRecorder.isTypeSupported?.(m),
      );
      const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      recorder.ondataavailable = (e) => e.data.size && rec.chunks.push(e.data);
      rec.recorder = recorder;
      recorder.start(100);
    } catch {
      recRef.current = null;
      setPhase("idle");
      setError("Нет доступа к микрофону — разреши его в браузере (или напиши команду текстом)");
    }
  };

  const stop = () => {
    const rec = recRef.current;
    recRef.current = null;
    if (!rec) return;
    const held = performance.now() - rec.started;
    if (rec.speech) {
      rec.speech.onend = () => {
        if (held < MIN_HOLD_MS || !rec.text) {
          setPhase("idle");
          if (!rec.text) setError("Не расслышал — держи клавишу и говори");
          return;
        }
        void sendText(rec.text);
      };
      rec.speech.stop();
      return;
    }
    const recorder = rec.recorder;
    if (!recorder) {
      setPhase("idle");
      return;
    }
    recorder.onstop = () => {
      releaseStreamLater();
      if (held < MIN_HOLD_MS) {
        setPhase("idle");
        setError("Держи клавишу, пока говоришь");
        return;
      }
      void sendAudio(new Blob(rec.chunks, { type: recorder.mimeType || "audio/webm" }));
    };
    recorder.stop();
  };

  // Клавиша голоса: по коду (раскладка не важна), удержание без автоповтора.
  const startRef = useRef(start);
  const stopRef = useRef(stop);
  startRef.current = start;
  stopRef.current = stop;
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.code !== live.current.pttCode || e.ctrlKey || e.metaKey || e.altKey) return;
      if (typing(e.target) || document.querySelector(".modal-backdrop")) return;
      e.preventDefault();
      e.stopPropagation();
      if (!e.repeat) {
        warmRef.current(); // модель выгрузилась за простой — грузится, пока владелец говорит
        void startRef.current();
      }
    };
    const up = (e: KeyboardEvent) => {
      if (e.code !== live.current.pttCode) return;
      if (!recRef.current) return;
      e.preventDefault();
      stopRef.current();
    };
    const blur = () => recRef.current && stopRef.current();
    window.addEventListener("keydown", down, true);
    window.addEventListener("keyup", up, true);
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("keydown", down, true);
      window.removeEventListener("keyup", up, true);
      window.removeEventListener("blur", blur);
    };
  }, []);

  useEffect(
    () => () => {
      window.clearTimeout(streamTimer.current);
      streamRef.current?.getTracks().forEach((t) => t.stop());
    },
    [],
  );

  const undo = async (commandId: number) => {
    try {
      await flushSettings();
      await voiceEditApi.undo(commandId);
      refreshView();
      reloadClip();
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Не отменилось");
    }
  };
  const decide = async (confirmationId: number, approve: boolean) => {
    try {
      await voiceEditApi.decide(confirmationId, approve);
      refreshView();
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Не вышло");
    }
  };
  const addMarker = async (t: number, label = "") => {
    if (clipId == null) return;
    await voiceEditApi.addMarker(clipId, Number(t.toFixed(2)), label);
    refreshView();
  };
  const moveMarker = async (id: number, t: number) => {
    qc.setQueryData<VoiceClipView>(["voice-edit", clipId], (old) =>
      old ? { ...old, markers: old.markers.map((m) => (m.id === id ? { ...m, t } : m)) } : old,
    );
    await voiceEditApi.moveMarker(id, Number(t.toFixed(2)));
    refreshView();
  };
  const deleteMarker = async (id: number) => {
    await voiceEditApi.deleteMarker(id);
    refreshView();
  };

  return {
    clipId, phase, heard, error, cursor, markers, pttCode, asr, logOpen, setLogOpen,
    commands: view.data?.commands ?? [],
    confirmations: view.data?.confirmations ?? [],
    brain: view.data?.settings.brain ?? "gemini",
    sendText, start, stop, undo, decide, addMarker, moveMarker, deleteMarker,
  };
}

export type VoiceEdit = ReturnType<typeof useVoiceEdit>;
