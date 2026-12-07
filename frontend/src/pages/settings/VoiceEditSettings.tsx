import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { type AsrProvider, type Brain, type GeminiThinking, type ReplyVoice, type VoiceEditSettings, voiceEditApi } from "@/api/voiceEdit";
import { useToast } from "@/components/Toast";
import "@/styles/voice-edit.css";

const ASR: { v: AsrProvider; label: string; hint: string }[] = [
  { v: "whisper", label: "Локальный Whisper", hint: "faster-whisper turbo в сервисе: бесплатно, без сети; модель грузится заранее, когда открыта монтажка" },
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

const MODEL_HINT: Record<string, string> = {
  "gemini-3.1-flash-lite": "быстрая: ~5 с на команду",
  "gemini-3.5-flash": "~7–9 с",
  "gemini-3.8-flash": "умнее, медленнее: ~8–15 с",
  "gemini-4-neon": "Gemini 4 Neon (основная)",
};
const THINKING: { v: GeminiThinking; label: string }[] = [
  { v: "low", label: "мало (быстро)" },
  { v: "minimal", label: "почти не думать" },
  { v: "medium", label: "средне" },
  { v: "high", label: "много (медленно)" },
  { v: "default", label: "как решит модель" },
];

/** Модель Gemini для голосовых команд и сколько ей думать: скорость ответа решают именно они. */
function GeminiModel({ data, onSave }: { data: VoiceEditSettings; onSave: (p: Partial<VoiceEditSettings>) => void }) {
  const current = data.gemini_model || "";
  const known = data.gemini_models ?? [];
  const custom = current !== "" && !known.includes(current);
  return (
    <div style={{ display: "grid", gap: 8, marginTop: 6 }}>
      <label className="field" style={{ margin: 0 }}>
        <span>Модель</span>
        <select
          className="input"
          value={custom ? "__custom" : current}
          onChange={(e) => e.target.value !== "__custom" && onSave({ gemini_model: e.target.value })}
        >
          <option value="">По умолчанию — {data.gemini_model_default}</option>
          {known.map((m) => (
            <option key={m} value={m}>
              {m}
              {MODEL_HINT[m] ? ` — ${MODEL_HINT[m]}` : ""}
            </option>
          ))}
          <option value="__custom">Другая…</option>
        </select>
      </label>
      {custom || current === "__custom" ? (
        <input
          className="input mono"
          defaultValue={custom ? current : ""}
          placeholder="gemini-…"
          onBlur={(e) => e.target.value.trim() && e.target.value.trim() !== current && onSave({ gemini_model: e.target.value.trim() })}
        />
      ) : null}
      <label className="field" style={{ margin: 0 }}>
        <span>Сколько думать</span>
        <select
          className="input"
          value={data.gemini_thinking}
          onChange={(e) => onSave({ gemini_thinking: e.target.value as GeminiThinking })}
        >
          {THINKING.map((t) => (
            <option key={t.v} value={t.v}>
              {t.label}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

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
        {data.brain === "gemini" ? <GeminiModel data={data} onSave={(patch) => save.mutate(patch)} /> : null}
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
