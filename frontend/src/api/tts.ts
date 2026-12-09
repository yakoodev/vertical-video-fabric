import { api } from "@/api/client";

/** Провайдеры озвучки (app/dubbing.py): gemini — бесплатно по ключу Gemini, polza — платно, none — тон. */
export type TtsProviderId = "gemini" | "polza" | "none";
/** Язык речи Polza (language_code, app/tts_language.py): auto — по тексту (кириллица → русский). */
export type TtsLanguage = "auto" | "ru" | "en";

export interface TtsProviderInfo {
  id: TtsProviderId;
  label: string;
  paid: boolean;
  model: string;
  models: string[];
  voice: string;
  voices: string[];
  /** Понимает ли указание «как говорить» (style). */
  style: boolean;
  /** Ключ провайдера задан на сервере. */
  configured: boolean;
  /** Polza: язык по умолчанию и модели, которые принимают выбор языка. */
  language?: string;
  language_models?: string[];
}

export interface TtsCatalog {
  default_provider: TtsProviderId;
  providers: TtsProviderInfo[];
  language?: { languages: { id: TtsLanguage; label: string }[]; default: TtsLanguage; models: Record<string, string[]> };
}

export interface TtsPreviewResult {
  ok: boolean;
  status: "estimate" | "done";
  provider: string;
  model: string;
  voice: string;
  style?: string;
  /** Какой язык ушёл в запрос (только Polza eleven-v4). */
  language?: string;
  text: string;
  paid: boolean;
  estimate_rub: number;
  cost_rub?: number;
  asset_id?: number;
  url?: string;
  duration?: number;
  cached?: boolean;
  note?: string;
}

export const ttsApi = {
  voices: () => api.get<TtsCatalog>("/api/tts/voices"),
  /** Проба голоса: gemini — бесплатно сразу; платное — без confirm только оценка. */
  preview: (body: {
    provider?: TtsProviderId;
    voice?: string;
    model?: string;
    style?: string;
    text?: string;
    confirm?: boolean;
    language?: TtsLanguage;
  }) =>
    api.post<TtsPreviewResult>("/api/tts/preview", body),
  /** Склейка голоса (app/voice_splice_tools.py): куски дублей → один файл библиотеки. */
  splice: (body: VoiceSpliceRequest) => api.post<VoiceSpliceResult>("/api/voice-splice", body),
  /** Слова файла голоса с временем (Whisper локально, кэш). */
  words: (body: { asset_id: number | string }) => api.post<VoiceWordsResult>("/api/voice-words", body),
};

/** Кусок склейки: файл и секунды «от–до» или слова подряд (text), или номера слов. */
export interface VoiceSplicePiece {
  asset_id: number | string;
  from?: number;
  to?: number;
  text?: string;
  word_from?: number;
  word_to?: number;
  gap_after?: number;
}

export interface VoiceSpliceRequest {
  pieces: VoiceSplicePiece[];
  gap?: number;
  crossfade_ms?: number;
  fade_ms?: number;
  /** Громкость каждого куска, LUFS (−16); false — не выравнивать. */
  target_lufs?: number | false;
  trim_silence?: boolean;
  label?: string;
}

export interface VoiceSpliceResult {
  ok: boolean;
  asset_id: number;
  url?: string;
  duration: number;
  lufs?: number | null;
  peak_dbfs?: number;
  pieces: { n: number; source: string; from: number; to: number; gain_db: number; at: [number, number]; text?: string }[];
}

export interface VoiceWordsResult {
  ok: boolean;
  asset_id: number;
  duration: number;
  text: string;
  words: { n: number; word: string; start: number; end: number }[];
}

/** Запасной список голосов Gemini, пока каталог не загрузился (то же, что app/dubbing.py GEMINI_TTS_VOICES). */
export const GEMINI_VOICES = [
  "Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe", "Autonoe",
  "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Algenib", "Rasalgethi",
  "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
  "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
];
