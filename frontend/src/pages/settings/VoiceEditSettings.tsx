import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { type AsrProvider, type Brain, type ReplyVoice, type VoiceEditSettings, voiceEditApi } from "@/api/voiceEdit";
import { useToast } from "@/components/Toast";
import "@/styles/voice-edit.css";

const ASR: { v: AsrProvider; label: string; hint: string }[] = [
  { v: "whisper", label: "Локальный Whisper", hint: "faster-whisper turbo в сервисе: бесплатно, без сети" },
  { v: "gemini", label: "Gemini", hint: "запись уходит в Gemini (ключ и прокси сервиса)" },
  { v: "browser", label: "Встроенное в браузер", hint: "распознаёт сам браузер (Chrome); текст приходит готовым" },
];
const BRAINS: { v: Brain; label: string; hint: string }[] = [
  { v: "gemini", label: "Gemini", hint: "ключ сервиса, через прокси — по умолчанию" },
  { v: "claude_sub", label: "Claude по подписке", hint: "команда встаёт в очередь, её забирает сессия Claude Code по MCP (voice_edit_next)" },
  { v: "claude_api", label: "Claude по API-ключу", hint: "платно: каждый запрос — с ключа Anthropic" },
];
const REPLY: { v: ReplyVoice; label: string }[] = [
  { v: "off", label: "Выключен — ответ текстом в панели" },
  { v: "local", label: "Локальный голос (позже)" },
  { v: "gemini", label: "Gemini TTS (позже)" },
  { v: "elevenlabs", label: "ElevenLabs через Polza (позже, платно)" },
];

/** Голосовой монтаж: кто распознаёт речь, кто правит клип («мозг»), отвечать ли голосом. */
export function VoiceEditSettingsPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const cfg = useQuery({ queryKey: ["voice-edit-settings"], queryFn: voiceEditApi.settings });
  const [key, setKey] = useState("");
  const save = useMutation({
    mutationFn: (patch: Partial<VoiceEditSettings> & { claude_key?: string }) => voiceEditApi.saveSettings(patch),
    onSuccess: (data) => {
      qc.setQueryData(["voice-edit-settings"], data);
      setKey("");
      toast.success("Сохранено");
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не сохранилось"),
  });
  const data = cfg.data;
  if (!data) return <span className="muted">Загружаю…</span>;
  return (
    <div style={{ display: "grid", gap: 16, maxWidth: 720 }}>
      <div className="panel" style={{ display: "grid", gap: 10 }}>
        <strong>Голосовой монтаж</strong>
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          В монтажке держи клавишу голоса (Настройки → Горячие клавиши, по умолчанию «` / ё») и говори: «поставь мем
          на второй метке», «сделай наезд здесь», «отмени». Отпустил — команда ушла, правки сразу на таймлайне. Каждая
          команда — один шаг отмены.
        </p>
      </div>
      <fieldset className="panel ve-set">
        <legend>Распознавание речи</legend>
        {ASR.map((o) => (
          <label key={o.v} className="ve-opt">
            <input type="radio" name="asr" checked={data.asr === o.v} onChange={() => save.mutate({ asr: o.v })} />
            <span>
              <b>{o.label}</b> <span className="muted">— {o.hint}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <fieldset className="panel ve-set">
        <legend>Кто правит клип («мозг»)</legend>
        {BRAINS.map((o) => (
          <label key={o.v} className="ve-opt">
            <input type="radio" name="brain" checked={data.brain === o.v} onChange={() => save.mutate({ brain: o.v })} />
            <span>
              <b>{o.label}</b> <span className="muted">— {o.hint}</span>
            </span>
          </label>
        ))}
        {data.brain === "claude_api" ? (
          <div style={{ display: "grid", gap: 8, marginTop: 6 }}>
            <span style={{ fontSize: 13 }}>
              Ключ: {data.claude_key_set ? <b>задан</b> : <span style={{ color: "var(--warn)" }}>не задан</span>}
            </span>
            <div style={{ display: "flex", gap: 8 }}>
              <input
                className="input mono"
                type="password"
                autoComplete="off"
                placeholder="sk-ant-…"
                value={key}
                onChange={(e) => setKey(e.target.value)}
              />
              <button className="btn" disabled={!key.trim() || save.isPending} onClick={() => save.mutate({ claude_key: key.trim() })}>
                Сохранить ключ
              </button>
            </div>
            <label className="field" style={{ margin: 0 }}>
              <span>Модель Claude</span>
              <input
                className="input mono"
                defaultValue={data.claude_model}
                onBlur={(e) => e.target.value.trim() !== data.claude_model && save.mutate({ claude_model: e.target.value.trim() })}
              />
            </label>
          </div>
        ) : null}
        {data.brain === "claude_sub" ? (
          <p className="muted" style={{ margin: "6px 0 0", fontSize: 13 }}>
            Чтобы команды выполнялись, в Claude Code должна быть открыта сессия с MCP сервиса и просьбой «бери голосовые
            команды» — она зовёт voice_edit_next и правит клип теми же инструментами. Пока сессии нет, команда ждёт в
            журнале монтажки со статусом «в очереди».
          </p>
        ) : null}
      </fieldset>
      <fieldset className="panel ve-set">
        <legend>Ответ голосом</legend>
        {REPLY.map((o) => (
          <label key={o.v} className="ve-opt">
            <input
              type="radio"
              name="reply"
              disabled={o.v !== "off"}
              checked={data.reply_voice === o.v}
              onChange={() => save.mutate({ reply_voice: o.v })}
            />
            <span className={o.v !== "off" ? "muted" : undefined}>{o.label}</span>
          </label>
        ))}
      </fieldset>
    </div>
  );
}
