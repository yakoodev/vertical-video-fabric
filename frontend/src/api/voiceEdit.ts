import { api, request } from "@/api/client";

// Голосовой монтаж (app/voice_edit_api.py): настройки, хоткеи монтажки, команды, общие метки, подтверждения.

export type AsrProvider = "whisper" | "gemini" | "browser";
export type Brain = "gemini" | "claude_api" | "claude_sub";
export type ReplyVoice = "off" | "local" | "gemini" | "elevenlabs";
export type GeminiThinking = "low" | "minimal" | "medium" | "high" | "default";

export interface VoiceEditSettings {
  asr: AsrProvider;
  brain: Brain;
  reply_voice: ReplyVoice;
  claude_model: string;
  gemini_model: string;
  gemini_thinking: GeminiThinking;
  gemini_model_default: string;
  gemini_models: string[];
  claude_key_set: boolean;
}

export interface Hotkeys {
  keys: Record<string, string>;
  defaults: Record<string, string>;
  actions: Record<string, string>;
}

export interface VoiceStep {
  label: string;
  ok: boolean | null;
  kind: string;
  tool?: string;
  t?: number | null;
  error?: string;
  confirmation_id?: number;
}

export type CommandStatus = "pending" | "taken" | "running" | "done" | "failed" | "undone";

export interface VoiceCommand {
  id: number;
  clip_plan_id: number;
  text: string;
  brain: string;
  asr: string;
  status: CommandStatus;
  reply: string;
  error: string;
  steps: VoiceStep[];
  changed_clips: number[];
  created_at: string;
}

export interface TimelineMarker {
  id: number;
  clip_plan_id: number;
  t: number;
  label: string;
  author: "user" | "agent";
  command_id: number | null;
}

export interface VoiceConfirmation {
  id: number;
  command_id: number;
  clip_plan_id: number;
  tool: string;
  label: string;
  status: "pending" | "rejected" | "done" | "failed";
}

export interface VoiceEvent {
  seq: number;
  type: string;
  clip_id: number;
  command_id?: number;
  t?: number;
  label?: string;
  status?: CommandStatus;
  text?: string;
  reply?: string;
  step?: VoiceStep;
  confirmation?: VoiceConfirmation;
  target?: number;
  title?: string;
  /** changed: кто правил мимо голосовой команды — ИИ-ассистент чата («chat») или агент по MCP («mcp»). */
  by?: string;
}

export interface VoiceClipView {
  clip_id: number;
  commands: VoiceCommand[];
  markers: TimelineMarker[];
  confirmations: VoiceConfirmation[];
  cursor: VoiceEvent | null;
  seq: number;
  settings: VoiceEditSettings;
}

export interface VoiceContext {
  playhead: number;
  selected_layer: unknown;
  selection: unknown;
  markers: { n: number; t: number; label: string; author: string }[];
}

export const voiceEditApi = {
  settings: () => api.get<VoiceEditSettings>("/api/voice-edit/settings"),
  /** Монтажка открыта: сервер прогревает локальный Whisper в фоне (если распознаёт он). */
  warm: () => api.post<{ asr: string; whisper: string }>("/api/voice-edit/warm"),
  saveSettings: (body: Partial<VoiceEditSettings> & { claude_key?: string }) =>
    request<VoiceEditSettings>("/api/voice-edit/settings", { method: "PUT", body }),
  hotkeys: () => api.get<Hotkeys>("/api/editor/hotkeys"),
  saveHotkeys: (keys: Record<string, string>) => request<Hotkeys>("/api/editor/hotkeys", { method: "PUT", body: { keys } }),
  clip: (clipId: number) => api.get<VoiceClipView>(`/api/voice-edit/clips/${clipId}`),
  sendAudio: (clipId: number, audio: Blob, context: VoiceContext) => {
    const form = new FormData();
    form.append("clip_id", String(clipId));
    form.append("context", JSON.stringify(context));
    form.append("audio", audio, audio.type.includes("ogg") ? "cmd.ogg" : audio.type.includes("mp4") ? "cmd.mp4" : "cmd.webm");
    return api.form<{ text: string; command: VoiceCommand | null; note?: string }>("/api/voice-edit/command", form);
  },
  sendText: (clipId: number, text: string, context: VoiceContext) =>
    api.post<{ text: string; command: VoiceCommand }>("/api/voice-edit/text", { clip_id: clipId, text, context }),
  undo: (commandId: number) => api.post<VoiceCommand>(`/api/voice-edit/commands/${commandId}/undo`),
  addMarker: (clipId: number, t: number, label: string) =>
    api.post<TimelineMarker>(`/api/voice-edit/clips/${clipId}/markers`, { t, label }),
  moveMarker: (id: number, t: number) => api.patch<TimelineMarker>(`/api/voice-edit/markers/${id}`, { t }),
  deleteMarker: (id: number) => api.del<TimelineMarker>(`/api/voice-edit/markers/${id}`),
  decide: (confirmationId: number, approve: boolean) =>
    api.post<{ ok?: boolean }>(`/api/voice-edit/confirmations/${confirmationId}`, { approve }),
};

/** Подпись клавиши по её коду: Backquote → «` / ё». */
export function keyLabel(code: string): string {
  const named: Record<string, string> = {
    Backquote: "` / ё",
    Space: "Пробел",
    CapsLock: "Caps Lock",
    AltRight: "Правый Alt",
    ControlRight: "Правый Ctrl",
    ShiftRight: "Правый Shift",
  };
  if (named[code]) return named[code];
  if (code.startsWith("Key")) return code.slice(3);
  if (code.startsWith("Digit")) return code.slice(5);
  return code;
}
