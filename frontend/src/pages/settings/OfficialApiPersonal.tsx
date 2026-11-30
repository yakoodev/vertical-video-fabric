import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { officialApi, type OfficialApiStatus, type OfficialPlatformStatus } from "@/api/accounts";
import { ApiError } from "@/api/client";
import { useToast } from "@/components/Toast";

const OFFICIAL_KEY = ["official-api"] as const;

function errText(e: unknown, fallback: string) {
  return e instanceof ApiError ? e.message : fallback;
}

/** YouTube: тип ключа (веб / личный режим Google) и файл ключа JSON. Секрет обратно не показываем. */
export function YouTubeClientSetup({ status }: { status: OfficialPlatformStatus }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [json, setJson] = useState("");
  const desktop = status.client_type === "desktop";
  const save = useMutation({
    mutationFn: (body: { client_json?: string; client_type?: "web" | "desktop" }) => officialApi.saveYouTube(body),
    onSuccess: (data: OfficialApiStatus, body) => {
      toast.success(body.client_json ? "Ключ из файла сохранён" : "Тип клиента сохранён");
      setJson("");
      qc.setQueryData(OFFICIAL_KEY, data);
    },
    onError: (e) => toast.error(errText(e, "Не удалось сохранить")),
  });
  return (
    <div style={{ display: "grid", gap: 10 }}>
      <label className="field">
        <span>Тип клиента</span>
        <select
          className="input"
          value={desktop ? "desktop" : "web"}
          disabled={save.isPending}
          onChange={(e) => save.mutate({ client_type: e.target.value as "web" | "desktop" })}
        >
          <option value="desktop">личный (для компьютера) — проще</option>
          <option value="web">веб (адрес возврата сервиса)</option>
        </select>
      </label>
      {desktop ? (
        <div className="muted" style={{ fontSize: 13, display: "grid", gap: 6 }}>
          <span>
            Личный режим Google: ключ создаётся на одной странице, без экрана согласия и без проверки, и не умирает через
            7 дней. Пустит только тот аккаунт Google, которым вы создали ключ.
          </span>
          <ol style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 4 }}>
            <li>
              Войдите в Google аккаунтом своего канала и откройте{" "}
              <a href={status.personal_deep_link} target="_blank" rel="noopener noreferrer">
                страницу личного режима
              </a>{" "}
              (если она не откроется с подсказками —{" "}
              <a href={status.personal_url} target="_blank" rel="noopener noreferrer">
                простой адрес
              </a>
              ). Тип клиента — «Desktop app».
            </li>
            <li>
              Нажмите «Download JSON» сразу: секрет Google показывает один раз. Вставьте содержимое файла ниже.
            </li>
            <li>
              Включите в том же проекте{" "}
              {(status.api_library ?? []).map((api, i) => (
                <span key={api.url}>
                  {i ? " и " : ""}
                  <a href={api.url} target="_blank" rel="noopener noreferrer">
                    {api.name}
                  </a>
                </span>
              ))}{" "}
              (кнопка «Enable»), если страница не включила их сама.
            </li>
            <li>У аккаунта ниже нажмите «Подключить канал».</li>
          </ol>
        </div>
      ) : null}
      <label className="field">
        <span>Файл ключа (JSON из консоли Google)</span>
        <textarea
          className="input"
          rows={3}
          value={json}
          onChange={(e) => setJson(e.target.value)}
          placeholder='{"installed": {"client_id": "…apps.googleusercontent.com", "client_secret": "…"}}'
          autoComplete="off"
          spellCheck={false}
        />
      </label>
      <div>
        <button
          className="btn primary sm"
          disabled={save.isPending || !json.trim()}
          onClick={() => save.mutate({ client_json: json.trim() })}
        >
          Сохранить ключ из файла
        </button>
      </div>
    </div>
  );
}

/** Личный режим: окно Google открывается отдельно, после «Разрешить» владелец вставляет адрес из строки браузера. */
export function DesktopPastePanel({
  authUrl,
  onDone,
  onCancel,
}: {
  authUrl: string;
  onDone: () => void;
  onCancel: () => void;
}) {
  const toast = useToast();
  const [url, setUrl] = useState("");
  const finish = useMutation({
    mutationFn: () => officialApi.finishDesktop(url.trim()),
    onSuccess: (res) => {
      toast.success(res.message || "Подключено");
      onDone();
    },
    onError: (e) => toast.error(errText(e, "Подключить не удалось")),
  });
  return (
    <div className="panel" style={{ display: "grid", gap: 8, fontSize: 13 }}>
      <strong>Подключение в личном режиме</strong>
      <ol style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 4 }}>
        <li>
          <a className="btn sm" href={authUrl} target="_blank" rel="noopener noreferrer">
            Открыть вход Google
          </a>{" "}
          — войдите тем аккаунтом, которым создавали ключ, выберите канал и нажмите «Разрешить».
        </li>
        <li>
          После этого откроется страница с ошибкой вроде «Не удаётся получить доступ к сайту» по адресу
          http://127.0.0.1:8765/… — <b>так и должно быть</b>, ничего не сломалось.
        </li>
        <li>Скопируйте адрес из строки браузера целиком и вставьте сюда. Адрес действует несколько минут.</li>
      </ol>
      <label className="field">
        <span>Вставь адрес из строки браузера</span>
        <input
          className="input"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="http://127.0.0.1:8765/?state=…&code=…"
          autoComplete="off"
          spellCheck={false}
        />
      </label>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        <button className="btn primary sm" disabled={finish.isPending || !url.trim()} onClick={() => finish.mutate()}>
          {finish.isPending ? "Подключаю…" : "Готово"}
        </button>
        <button className="btn ghost sm" disabled={finish.isPending} onClick={onCancel}>
          Отмена
        </button>
      </div>
    </div>
  );
}

/** Подсказка у поля cookie YouTube: как снять вход, который проживёт долго. */
export function YouTubeCookieGuide() {
  return (
    <div className="muted" style={{ fontSize: 12, display: "grid", gap: 4 }}>
      <strong style={{ fontSize: 13 }}>Как снять куки YouTube, чтобы вход не умирал</strong>
      <ol style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 2 }}>
        <li>Откройте приватное окно (инкогнито) или Firefox и войдите там в аккаунт Google канала.</li>
        <li>В этом же окне откройте youtube.com и accounts.google.com.</li>
        <li>
          Выгрузите куки обоих сайтов — youtube.com и google.com — расширением вроде Cookie-Editor (JSON) или
          «Get cookies.txt», и вставьте сюда одним куском.
        </li>
        <li>Закройте окно и больше не открывайте этот вход. В обычном браузере им не пользуйтесь.</li>
      </ol>
      <span>
        Почему: Google каждые ~10 минут меняет часть входа; если тем же входом пользуется ваш браузер, он перебивает
        копию сервиса, и та умирает. Сервис сам продлевает вход через google.com, поэтому нужны куки обоих сайтов.
      </span>
    </div>
  );
}
