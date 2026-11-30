"""Публичные страницы «Условия» и «Конфиденциальность» — их адреса просит проверка приложения TikTok.

Без входа (``/legal/terms``, ``/legal/privacy``): проверяющий TikTok не входит в сервис. Текст нейтральный: это
личный инструмент одного владельца, не сервис для других людей. По-русски и по-английски.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

_STYLE = """
body{font:16px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:760px;margin:0 auto;padding:32px 16px;
color:#1d1d1f;background:#fff}h1{font-size:26px;margin:0 0 4px}h2{font-size:19px;margin:28px 0 6px}
.note{background:#f3f4f6;border-radius:8px;padding:10px 14px;margin:14px 0}hr{margin:36px 0;border:0;border-top:1px solid #ddd}
@media (prefers-color-scheme: dark){body{color:#e8e8ea;background:#111}.note{background:#222}hr{border-top-color:#333}}
a{color:#2563eb}
"""

_TERMS_RU = """
<h1>Условия использования</h1>
<p class="note">Vertical Video Fabric — личный инструмент одного владельца для подготовки и публикации его собственных
коротких видео на его собственных аккаунтах. Это не публичный сервис: регистрации для других людей нет.</p>
<h2>1. Что делает инструмент</h2>
<p>Помогает владельцу монтировать ролики и отправлять их на его аккаунты YouTube и TikTok через официальные API
этих площадок (для TikTok — черновиком во «входящие», публикует владелец сам в приложении).</p>
<h2>2. Кто пользуется</h2>
<p>Только владелец инструмента. Доступ к интерфейсу закрыт паролем. Подключаются только аккаунты, которыми владелец
управляет сам.</p>
<h2>3. Правила площадок</h2>
<p>Публикации подчиняются условиям YouTube и TikTok. Владелец отвечает за содержание своих роликов и соблюдение
правил площадок и авторских прав.</p>
<h2>4. Отказ от гарантий</h2>
<p>Инструмент предоставляется «как есть», без гарантий. Площадки могут менять свои API и ограничения.</p>
<h2>5. Отключение</h2>
<p>Доступ к аккаунту можно отозвать в любой момент в настройках Google или TikTok, а также кнопкой «Отключить»
в самом инструменте.</p>
"""

_TERMS_EN = """
<h1>Terms of Service</h1>
<p class="note">Vertical Video Fabric is a personal tool run by a single owner to prepare and publish the owner's own
short videos to the owner's own accounts. It is not a public service and does not accept sign-ups from other people.</p>
<h2>1. What it does</h2>
<p>It helps the owner edit videos and send them to the owner's YouTube and TikTok accounts through the platforms'
official APIs (for TikTok, as a draft to the inbox; the owner publishes it in the TikTok app).</p>
<h2>2. Who uses it</h2>
<p>Only the owner. The interface is password protected. Only accounts the owner manages are connected.</p>
<h2>3. Platform rules</h2>
<p>Uploads are subject to the YouTube and TikTok terms. The owner is responsible for the content and for complying with
platform rules and copyright.</p>
<h2>4. No warranty</h2>
<p>The tool is provided "as is", without warranty. Platforms may change their APIs and limits.</p>
<h2>5. Disconnecting</h2>
<p>Access can be revoked at any time in the Google or TikTok account settings, or with the "Disconnect" button in the
tool.</p>
"""

_PRIVACY_RU = """
<h1>Политика конфиденциальности</h1>
<p class="note">Vertical Video Fabric — личный инструмент одного владельца. Данные других людей он не собирает.</p>
<h2>1. Какие данные хранятся</h2>
<p>Токены доступа к аккаунтам владельца (YouTube, TikTok), идентификатор и название канала/профиля, ролики, их
заголовки и описания, а также статистика просмотров опубликованных роликов.</p>
<h2>2. Зачем</h2>
<p>Только чтобы загружать ролики владельца на его аккаунты и показывать ему статистику этих роликов.</p>
<h2>3. Где и как</h2>
<p>На сервере владельца. Токены хранятся в зашифрованном виде и никому не передаются. Данные не продаются и не
используются для рекламы.</p>
<h2>4. Передача третьим лицам</h2>
<p>Данные уходят только в API самих площадок (Google/YouTube, TikTok) — ровно то, что нужно для загрузки и статистики.</p>
<h2>5. Удаление</h2>
<p>Отключение аккаунта в инструменте удаляет его токены. Доступ также отзывается в настройках Google или TikTok.</p>
"""

_PRIVACY_EN = """
<h1>Privacy Policy</h1>
<p class="note">Vertical Video Fabric is a personal tool run by a single owner. It does not collect data about other
people.</p>
<h2>1. Data stored</h2>
<p>Access tokens for the owner's accounts (YouTube, TikTok), the channel/profile id and name, the videos with their
titles and descriptions, and view statistics of published videos.</p>
<h2>2. Purpose</h2>
<p>Only to upload the owner's videos to the owner's accounts and to show the owner statistics for those videos.</p>
<h2>3. Where and how</h2>
<p>On the owner's server. Tokens are stored encrypted and are not shared. Data is not sold and not used for
advertising.</p>
<h2>4. Third parties</h2>
<p>Data is sent only to the platforms' own APIs (Google/YouTube, TikTok), exactly as needed for uploads and
statistics.</p>
<h2>5. Deletion</h2>
<p>Disconnecting an account in the tool deletes its tokens. Access can also be revoked in the Google or TikTok
settings.</p>
"""


def _page(title: str, ru: str, en: str) -> HTMLResponse:
    body = (f"<!doctype html><html lang=\"ru\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>{title}</title>"
            f"<style>{_STYLE}</style></head><body>{ru}<hr><div lang=\"en\">{en}</div>"
            "<hr><p><a href=\"/legal/terms\">Условия / Terms</a> · <a href=\"/legal/privacy\">"
            "Конфиденциальность / Privacy</a></p></body></html>")
    return HTMLResponse(body, headers={"Cache-Control": "public, max-age=3600"})


def build_legal_router() -> APIRouter:
    router = APIRouter()

    @router.get("/legal/terms", include_in_schema=False)
    def legal_terms() -> HTMLResponse:
        return _page("Условия использования · Terms of Service", _TERMS_RU, _TERMS_EN)

    @router.get("/legal/privacy", include_in_schema=False)
    def legal_privacy() -> HTMLResponse:
        return _page("Конфиденциальность · Privacy Policy", _PRIVACY_RU, _PRIVACY_EN)

    return router
