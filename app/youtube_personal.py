"""YouTube Data API через «личный режим» Google (Personal mode): клиент «для компьютера» (Desktop).

Google Auth Platform умеет создать проект и ключ OAuth за один шаг на странице
``console.cloud.google.com/auth/overview/personal``: без экрана согласия, без проверки приложения и без 7-дневного
срока токена. Разрешить доступ может только тот Google-аккаунт, который ключ создал (другие — ``client_user_mismatch``).
Ключ такого режима — «для компьютера»: Google пускает его только на адрес возврата своего же компьютера
(loopback, ``http://127.0.0.1:<порт>/``). Сервис живёт не там, поэтому вход идёт так:

1. «Подключить канал» — окно согласия Google (state + PKCE S256, как в RFC 7636);
2. после «Разрешить» браузер владельца открывает ``http://127.0.0.1:8765/?code=…&state=…`` — страница не
   открывается, так и задумано;
3. владелец копирует адрес из строки браузера в поле «Вставь адрес из строки браузера»;
4. сервис достаёт ``code`` и ``state``, сверяет state (одноразовый, той же кукой браузера, что и веб-вход) и меняет код
   на токены с тем же адресом возврата и ``code_verifier``. Дальше всё как у веб-входа: канал, токены, «Подключено».

Веб-клиент (``app/providers/youtube_api.py``, адрес возврата сервиса) остаётся как был; тип клиента выбирается в
«Публикации → Аккаунты → YouTube API» (``client_type``: ``web`` / ``desktop``).

Параметры ссылки на страницу личного режима (``apis``, ``clientType``) Google не документирует — их имена взяты из
gogcli PR #1360 (там ``clientType=desktop``). Значения ``apis`` у Google — внутренние коды; сервисных имён YouTube
страница может не узнать, поэтому рядом всегда показываем и простой адрес, и ссылки на включение API в библиотеке.
"""

from __future__ import annotations

import json
import secrets
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from app import official_api as O
from app.providers import youtube_api as Y

PERSONAL_URL = "https://console.cloud.google.com/auth/overview/personal"
PERSONAL_APIS = ("youtube.googleapis.com", "youtubeanalytics.googleapis.com")
API_LIBRARY_URL = "https://console.cloud.google.com/apis/library/"
API_NAMES = {"youtube.googleapis.com": "YouTube Data API v3", "youtubeanalytics.googleapis.com": "YouTube Analytics API"}
LOOPBACK_PORT = 8765
LOOPBACK_REDIRECT = f"http://127.0.0.1:{LOOPBACK_PORT}/"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1", "[::1]")
CLIENT_TYPES = ("web", "desktop")
CLIENT_JSON_MAX = 20_000
PASTE_MAX = 4_000
_CLIENT_ID_SUFFIX = ".apps.googleusercontent.com"

MISMATCH_TEXT = ("Этот ключ личного режима пускает только тот Google-аккаунт, который его создал (client_user_mismatch). "
                 "Войдите в окне Google этим аккаунтом или создайте ключ, войдя в консоль нужным аккаунтом")
BRAND_HINT = ("В личном режиме бренд-каналы могут не открываться. Если нужен бренд-канал — подключите его через "
              "веб-ключ (обычный режим, приложение «Опубликовано»): docs/official-publishing.md")
_ERROR_TEXT = {
    "client_user_mismatch": MISMATCH_TEXT,
    "access_denied": "Вход отменён в окне Google — нажмите «Подключить канал» ещё раз и выберите «Разрешить»",
    "admin_policy_enforced": "Администратор аккаунта Google запретил этот доступ (admin_policy_enforced)",
    "org_internal": "Ключ только для своей организации Google (org_internal) — войдите аккаунтом организации",
    "invalid_request": "Google не принял запрос входа (invalid_request) — нажмите «Подключить канал» ещё раз",
}


# --------------------------------------------------------------------------- #
# Ключ: тип клиента и файл JSON из консоли
# --------------------------------------------------------------------------- #


def personal_links() -> dict:
    """Ссылки для экрана настройки: страница личного режима (простая и с подсказками) и включение API."""
    query = urlencode({"apis": ",".join(PERSONAL_APIS), "clientType": "desktop"}, safe=",")
    return {
        "personal_url": PERSONAL_URL,
        "personal_deep_link": f"{PERSONAL_URL}?{query}",
        "api_library": [{"name": API_NAMES[api], "url": API_LIBRARY_URL + api} for api in PERSONAL_APIS],
    }


def client_type(store: Any) -> str:
    value = str(O.load_config(store, "youtube").get("client_type") or "").strip().lower()
    return value if value in CLIENT_TYPES else "web"


def parse_client_json(text: str) -> dict:
    """Файл ключа из консоли Google (``{"installed": {...}}`` — для компьютера, ``{"web": {...}}`` — веб) →
    ``{client_id, client_secret, client_type}``. Ошибки — без значений из файла: в них секрет."""
    text = str(text or "").strip()
    if not text:
        raise ValueError("client_json: пусто — вставьте содержимое скачанного файла ключа")
    if len(text) > CLIENT_JSON_MAX:
        raise ValueError("client_json: слишком длинно — нужен файл ключа OAuth (client_secret_….json)")
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("client_json: это не JSON — вставьте файл ключа целиком, от { до }") from None
    if not isinstance(data, dict):
        raise ValueError("client_json: ждём объект вида {\"installed\": {…}}")
    kind = ""
    body: Any = data
    if isinstance(data.get("installed"), dict):
        kind, body = "desktop", data["installed"]
    elif isinstance(data.get("web"), dict):
        kind, body = "web", data["web"]
    client_id = str(body.get("client_id") or "").strip()
    secret = str(body.get("client_secret") or "").strip()
    if not client_id.endswith(_CLIENT_ID_SUFFIX) or len(client_id) > 512 or any(ord(c) < 33 for c in client_id):
        raise ValueError("client_json: в файле нет client_id Google (…apps.googleusercontent.com)")
    if not secret or len(secret) > 512 or any(ord(c) < 33 or ord(c) == 127 for c in secret):
        raise ValueError("client_json: в файле нет client_secret — скачайте JSON сразу при создании ключа "
                         "(секрет Google показывает один раз)")
    return {"client_id": client_id, "client_secret": secret, "client_type": kind}


# --------------------------------------------------------------------------- #
# Вход: окно согласия и вставленный адрес
# --------------------------------------------------------------------------- #


def new_verifier() -> str:
    """PKCE: 64 символа из набора RFC 7636 (буквы, цифры, «-», «_»)."""
    return secrets.token_urlsafe(48)[:64]


def auth_url(client_id: str, state: str, verifier: str, first_connect: bool) -> str:
    """Окно согласия Google для клиента «для компьютера»: те же права и выбор аккаунта, что у веб-входа, адрес
    возврата — loopback, плюс PKCE S256."""
    base = Y.auth_url(client_id, LOOPBACK_REDIRECT, state, first_connect)
    return f"{base}&{urlencode({'code_challenge': O.pkce_s256(verifier), 'code_challenge_method': 'S256'})}"


def error_text(code: str, description: str = "") -> str:
    code = str(code or "").strip()
    if code in _ERROR_TEXT:
        return _ERROR_TEXT[code]
    detail = f" ({description})" if description else ""
    return O.safe_text(f"Google вернул ошибку входа: {code}{detail}", 300)


def parse_pasted(text: str) -> dict:
    """Адрес из строки браузера (``http://127.0.0.1:8765/?state=…&code=…``) → ``{code, state, error}``.
    Принимает и адрес без ``http://``, и одну строку параметров (``state=…&code=…``)."""
    text = str(text or "").strip()
    if not text:
        raise O.OfficialApiError("Вставьте адрес из строки браузера целиком — он начинается с http://127.0.0.1")
    if len(text) > PASTE_MAX or any(ord(c) < 32 for c in text):
        raise O.OfficialApiError("Это не похоже на адрес из строки браузера — скопируйте его целиком, одной строкой")
    if "://" not in text and text.split("/", 1)[0].split(":", 1)[0].lower() in LOOPBACK_HOSTS:
        text = "http://" + text
    if "://" in text:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
        if host not in LOOPBACK_HOSTS:
            raise O.OfficialApiError(f"Нужен адрес, который открылся после «Разрешить»: он начинается с "
                                     f"{LOOPBACK_REDIRECT} (страница не открывается — так и должно быть)")
        query = parts.query
    else:
        query = text.lstrip("?")
    params = parse_qs(query, keep_blank_values=False)

    def one(name: str) -> str:
        values = params.get(name) or [""]
        return str(values[0]).strip()

    out = {"code": one("code"), "state": one("state"), "error": one("error"),
           "error_description": one("error_description")[:200]}
    if not out["code"] and not out["error"]:
        raise O.OfficialApiError("В адресе нет кода входа (code=…). Скопируйте адрес из строки браузера целиком "
                                 "сразу после «Разрешить»")
    return out


def check_state(state: str, browser_state: str) -> None:
    """State из вставленного адреса должен быть от входа, начатого в этом браузере (кука с хэшем state)."""
    if not state:
        raise O.OfficialApiError("В адресе нет state — скопируйте адрес из строки браузера целиком")
    if not browser_state:
        raise O.OfficialApiError("Вход начат в другом браузере или устарел — нажмите «Подключить канал» ещё раз здесь")
    if not secrets.compare_digest(str(browser_state), O.state_cookie_value(state)):
        raise O.OfficialApiError("Адрес не от этого входа (state не совпал). Нажмите «Подключить канал» ещё раз и "
                                 "вставьте адрес, который откроется после него")


# --------------------------------------------------------------------------- #
# Код → токены → канал
# --------------------------------------------------------------------------- #


def _token_error(response: httpx.Response) -> O.OfficialApiError:
    data = O.json_or_empty(response)
    code = str(data.get("error") or "")
    if code == "invalid_grant":
        # При обмене кода это не отзыв доступа, а негодный код: живёт минуты и срабатывает один раз.
        return O.OfficialApiError("Код входа не подошёл: он живёт несколько минут и срабатывает один раз. "
                                  "Нажмите «Подключить канал» ещё раз и вставьте новый адрес")
    if code == "client_user_mismatch":
        return O.OfficialApiError(MISMATCH_TEXT)
    if code == "redirect_uri_mismatch":
        return O.OfficialApiError(f"Google не принял адрес возврата {LOOPBACK_REDIRECT}: похоже, ключ не «для "
                                  "компьютера». Выберите тип клиента «веб» или создайте ключ в личном режиме")
    return Y._token_error(response)


def exchange_code(store: Any, code: str, verifier: str, proxy_url: str = "") -> dict:
    client_id, client_secret = O.client_credentials(store, "youtube")
    with O.http_client(proxy_url) as http:
        response = http.post(Y.TOKEN_URL, data={
            "code": code, "client_id": client_id, "client_secret": client_secret, "code_verifier": verifier,
            "redirect_uri": LOOPBACK_REDIRECT, "grant_type": "authorization_code"})
    if response.status_code != 200:
        raise _token_error(response)
    data = O.json_or_empty(response)
    if not data.get("access_token"):
        raise O.OfficialApiError("Google не вернул access-токен")
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token") or "",
        "expires_at": O.expires_at(data.get("expires_in")),
        "scope": data.get("scope") or "",
    }


def token_channel(access_token: str, proxy_url: str = "") -> dict | None:
    """Канал, на который выдан токен (``channels.list mine=true``): id, имя, @ник. Нет канала — None."""
    with O.http_client(proxy_url) as http:
        response = http.get(f"{Y.API}/channels", params={"part": "snippet", "mine": "true"},
                            headers={"Authorization": f"Bearer {access_token}"})
    if response.status_code != 200:
        raise O.OfficialApiError(Y._api_error_text(response, "channels.list"))
    items = O.json_or_empty(response).get("items") or []
    if not items:
        return None
    item = items[0] if isinstance(items[0], dict) else {}
    snippet = item.get("snippet") or {}
    return {"id": str(item.get("id") or ""), "title": str(snippet.get("title") or ""),
            "handle": str(snippet.get("customUrl") or "")}


def channel_matches(expected: str, channel: dict) -> bool:
    """Канал аккаунта (``accounts.handle``: UC…, @ник или имя) совпадает с каналом токена? Пусто — любой."""
    expected = str(expected or "").strip()
    if not expected:
        return True
    if expected.startswith("UC"):
        return expected == channel.get("id")
    if expected.startswith("@"):
        handle = str(channel.get("handle") or "").strip()
        handle = handle if handle.startswith("@") else f"@{handle}"
        return handle.lower() == expected.lower()
    return expected.casefold() == str(channel.get("title") or "").strip().casefold()


def connect(store: Any, account_id: int, code: str, verifier: str, use_method: bool = False) -> dict:
    """Код из вставленного адреса → токены → канал → сохранить у аккаунта (как веб-вход). Токен выдан не на тот
    канал, что указан у аккаунта, или канала нет — понятный отказ с советом про бренд-каналы."""
    account = store.get_account(int(account_id))
    proxy_url = store.get_account_proxy_url(int(account_id))
    tokens = exchange_code(store, code, verifier, proxy_url)
    scope = tokens.pop("scope", "")
    if scope and Y.UPLOAD_SCOPE not in scope.split():
        raise O.OfficialApiError("Не выдано право на загрузку видео — при входе отметьте все галочки")
    if not tokens.get("refresh_token"):
        previous = O.load_tokens(store, int(account_id))
        if not previous.get("refresh_token"):
            raise O.OfficialApiError("Google не выдал refresh-токен — нажмите «Переподключить» (с согласием)")
        tokens["refresh_token"] = previous["refresh_token"]
    channel = token_channel(tokens["access_token"], proxy_url)
    if channel is None:
        raise O.OfficialApiError("У выбранного входа Google нет канала YouTube. " + BRAND_HINT)
    expected = str(account.get("handle") or "").strip()
    if not channel_matches(expected, channel):
        name = channel["title"] or channel["id"]
        raise O.OfficialApiError(f"Доступ выдан на канал «{name}», а у аккаунта указан {expected}. Войдите ещё раз и "
                                 "выберите именно этот канал. " + BRAND_HINT)
    return O.save_connection(store, int(account_id), tokens, channel["id"], channel["title"], scope,
                             use_method="api" if use_method else "")
