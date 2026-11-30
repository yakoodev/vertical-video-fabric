"""Сессии аккаунтов (docs/research/autoposting-2026-11-30.md, рекомендация 3): один адрес на аккаунт без молчаливых
запасных, настоящий UA браузерных путей и предупреждение о чужом UA импорта, атомарная запись ротаций, редкий TikTok
Studio по одному аккаунту, «Войти в браузере сервиса». Без сети, без Chromium и без node: процессы подменены."""

from __future__ import annotations

import json
import logging
import queue
import subprocess
import threading
from datetime import datetime, timedelta

import pytest

from app import account_session as A
from app import browser_login as BL
from app import platform_stats as PS
from app import session_keepalive as K
from app import tiktok_studio_collect as C
from app.cookies import CookieRecord
from app.crypto import CookieCipher
from app.db import Database
from app.providers.base import ProviderResult
from app.settings import settings
from app.store import AppStore
from app.worker import JobWorker

PROXY = "http://user:s3cret@proxy.example:8080"
OTHER = "http://user2:pw2@proxy2.example:9090"
GLOBAL = "http://g:gsecret@global.example:3128"
TT = "sessionid=S1; msToken=OLD; ttwid=T1"
FIREFOX = "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:157.0) Gecko/20100101 Firefox/157.0"
CHROME_131 = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "runtime_dir", tmp_path / "runtime")
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.ensure_dirs()
    monkeypatch.setenv("ACCOUNT_PROXY_FALLBACK", "")  # боевое правило: без своего прокси — никуда
    db = Database(tmp_path / "app.sqlite")
    db.init()
    return AppStore(db, CookieCipher(tmp_path / "secret.key"))


def _row(store, account_id) -> dict:
    return dict(store.db.query_one("SELECT * FROM accounts WHERE id = ?", (account_id,)))


def _values(store, account_id) -> dict:
    return {c.name: c.value for c in store.get_account_cookies(account_id)}


# --------------------------------------------------------------------------- #
# Один адрес на аккаунт
# --------------------------------------------------------------------------- #


def test_no_own_proxy_means_no_requests_until_owner_allows(store):
    store.set_app_setting("global_proxy_url", GLOBAL, encrypted=True)
    acc = store.upsert_account("tiktok", "bare", TT)
    with pytest.raises(A.AccountProxyMissing) as err:
        store.get_account_proxy_url(acc["id"])
    assert "«bare»" in str(err.value) and "gsecret" not in str(err.value)
    assert store.list_accounts()[0]["proxy_display"] == "no proxy"

    A.set_session_settings(store, acc["id"], {"proxy_policy": "global"})
    assert store.get_account_proxy_url(acc["id"]) == GLOBAL
    A.set_session_settings(store, acc["id"], {"proxy_policy": "direct"})
    assert store.get_account_proxy_url(acc["id"]) == ""
    store.set_account_proxy(acc["id"], PROXY)  # свой прокси важнее любого правила
    assert store.get_account_proxy_url(acc["id"]) == PROXY
    with pytest.raises(ValueError):
        A.set_session_settings(store, acc["id"], {"proxy_policy": "anything"})


def test_allowed_global_proxy_that_is_not_set_is_refused_not_direct(store):
    acc = store.upsert_account("tiktok", "g", TT)
    A.set_session_settings(store, acc["id"], {"proxy_policy": "global"})
    with pytest.raises(A.AccountProxyMissing):
        store.get_account_proxy_url(acc["id"])


def test_migration_keeps_the_address_existing_accounts_used_and_marks_it(store):
    store.set_app_setting("global_proxy_url", GLOBAL, encrypted=True)
    old = store.upsert_account("tiktok", "old", TT)
    own = store.upsert_account("tiktok", "own", TT, proxy_url=PROXY)
    assert A.migrate_proxy_policy(store) == [old["id"]]
    assert A.migrate_proxy_policy(store) is None  # один раз
    assert store.get_account_proxy_url(old["id"]) == GLOBAL
    assert _row(store, old["id"])["proxy_policy_auto"] == 1 and _row(store, own["id"])["proxy_policy"] == ""
    health = {h["label"]: h for h in A.health(store)}
    assert "выставлено при обновлении" in health["old"]["warnings"][0]["text"]
    new = store.upsert_account("tiktok", "new", TT)  # после обновления — строгое правило
    with pytest.raises(A.AccountProxyMissing):
        store.get_account_proxy_url(new["id"])


def test_worker_refuses_upload_without_allowed_address(store, tmp_path, monkeypatch):
    acc = store.upsert_account("tiktok", "bare", TT)
    calls = []

    class Provider:
        def __init__(self, platform):
            pass

        def upload(self, **kwargs):
            calls.append(kwargs)
            return ProviderResult(status="succeeded", remote_id="1")

    monkeypatch.setattr("app.worker.get_provider", Provider)
    video = tmp_path / "v.mp4"
    video.write_bytes(b"0" * 64)
    with video.open("rb") as fh:
        job = store.create_job(fh, "v.mp4", "t", "", [acc["id"]], "public", True)
    assert JobWorker(store).process_once()
    target = store.get_job(job["id"])["targets"][0]
    assert not calls and target["status"] == "failed" and "нет своего прокси" in target["error"]


def test_keepalive_skips_accounts_without_allowed_address(store, monkeypatch):
    bare = store.upsert_account("tiktok", "bare", TT)
    own = store.upsert_account("tiktok", "own", TT, proxy_url=PROXY)
    store.set_account_keepalive(bare["id"], True)
    ids = [r["id"] for r in K.eligible(store)]
    assert ids == [own["id"]]


def test_stats_of_an_account_post_use_only_its_address(store, monkeypatch):
    acc = store.upsert_account("tiktok", "d", TT)
    A.set_session_settings(store, acc["id"], {"proxy_policy": "direct"})
    monkeypatch.setattr("app.proxy_config.download_proxy", lambda: GLOBAL)
    envs = []

    def fake_run(args, **kw):
        envs.append(kw.get("env"))
        return subprocess.CompletedProcess(args, 1, "", "ERROR: blocked")

    monkeypatch.setattr(PS.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError):
        PS._fetch_one(store, {"remote_url": "https://www.tiktok.com/@/video/1234567890", "account_id": acc["id"]}, {})
    assert envs == [None]  # одна попытка с адреса сервера, без запасного прокси загрузок
    bare = store.upsert_account("tiktok", "bare", TT)
    with pytest.raises(PS.StatsSkipped):
        PS._fetch_one(store, {"remote_url": "https://www.tiktok.com/@/video/1234567890", "account_id": bare["id"]}, {})


def test_health_warns_about_shared_proxy_and_missing_proxy(store):
    a = store.upsert_account("tiktok", "сова", TT, proxy_url=PROXY)
    b = store.upsert_account("tiktok", "yakoodev", TT, proxy_url=PROXY)
    c = store.upsert_account("youtube", "yt", "SID=1; HSID=2; SSID=3; APISID=4; SAPISID=5", proxy_url=OTHER)
    store.upsert_account("tiktok", "bare", TT)
    store.db.execute("UPDATE accounts SET proxy_ip = '203.0.113.9' WHERE id IN (?, ?)", (a["id"], c["id"]))
    health = {h["label"]: h for h in A.health(store)}
    keys = lambda label: {w["key"] for w in health[label]["warnings"]}  # noqa: E731
    shared = next(w for w in health["сова"]["warnings"] if w["key"] == "shared_proxy")
    assert "«yakoodev»" in shared["text"] and "«yt»" in shared["text"]  # тот же прокси и тот же адрес выхода
    assert "shared_proxy" in keys("yt")
    assert health["bare"]["warnings"][0]["level"] == "error" and health["bare"]["warnings"][0]["key"] == "no_proxy"
    dump = json.dumps(health, ensure_ascii=False)
    assert "s3cret" not in dump and "pw2" not in dump


# --------------------------------------------------------------------------- #
# Настоящий UA
# --------------------------------------------------------------------------- #


def test_browser_paths_use_the_service_chromium_ua_and_warn_about_import_mismatch(store, monkeypatch):
    monkeypatch.setenv("SERVICE_CHROMIUM_VERSION", "131.0.6778.85")
    acc = store.upsert_account("tiktok", "owl", TT, proxy_url=PROXY, user_agent=FIREFOX)
    assert _row(store, acc["id"])["ua_source"] == "import"
    seen = {}

    def runner(args, **kw):
        seen.update(kw["env"])
        out = {"status": "ok", "url": "https://www.tiktok.com/foryou", "signals": {"user": "owl"},
               "cookies": [{"name": "sessionid", "value": "S1", "domain": ".tiktok.com"}]}
        return subprocess.CompletedProcess(args, 0, json.dumps(out), "")

    K.run_browser(store, K._account_row(store, acc["id"]), 0, runner=runner)
    assert seen["KA_UA"] == CHROME_131 and seen["KA_PROXY"] == PROXY  # Chromium — со своим UA, не Firefox
    assert json.loads(seen["KA_CONFIG"])["timezoneId"]
    warning = next(w for w in A.health(store)[0]["warnings"] if w["key"] == "ua_mismatch")
    assert "Firefox 157 · Linux" in warning["text"] and "Chrome 131" in warning["text"]
    # HTTP-путь загрузки — по-прежнему с UA импорта (app/worker.py берёт accounts.user_agent).
    assert store.get_account(acc["id"])["user_agent"] == FIREFOX


def test_service_browser_login_ua_is_used_everywhere_and_no_warning(store, monkeypatch):
    monkeypatch.setenv("SERVICE_CHROMIUM_VERSION", "131.0.6778.85")
    acc = store.create_browser_account("tiktok", "fresh", PROXY)
    store.save_browser_login(acc["id"], [CookieRecord("sessionid", "S9", ".tiktok.com")], CHROME_131)
    row = K._session_row(store, acc["id"])
    assert A.browser_user_agent(store, row) == CHROME_131
    health = A.health(store)[0]
    assert health["method"] == "browser" and not [w for w in health["warnings"] if w["key"].startswith("ua_")]
    assert health["session"]["ok_at"] and not health["needs_login"]


def test_ua_summary_and_mismatch_rules():
    assert A.ua_summary(FIREFOX) == "Firefox 157 · Linux"
    assert A.ua_mismatch(FIREFOX, CHROME_131)
    assert not A.ua_mismatch(CHROME_131, CHROME_131)
    windows_chrome = CHROME_131.replace("X11; Linux x86_64", "Windows NT 10.0; Win64; x64")
    assert A.ua_mismatch(windows_chrome, CHROME_131)  # тот же Chrome, но другая система — для площадки другой браузер
    assert A.ua_for_version("131.0.6778.85") == CHROME_131 and A.ua_for_version("") == ""


# --------------------------------------------------------------------------- #
# Запись ротаций обратно
# --------------------------------------------------------------------------- #


def test_rotated_cookie_write_back_is_atomic_across_threads(store):
    acc = store.upsert_account("tiktok", "tt", TT, proxy_url=PROXY)
    errors = []

    def writer(prefix):
        try:
            for i in range(15):
                store.update_account_cookie_values(acc["id"], {f"{prefix}_{i}": "v", "msToken": f"{prefix}{i}"})
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(p,)) for p in ("a", "b", "c")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    values = _values(store, acc["id"])
    assert not errors
    assert all(f"{p}_{i}" in values for p in "abc" for i in range(15))  # ни одна запись не затёрла другую
    assert values["sessionid"] == "S1" and _row(store, acc["id"])["cookies_rotated_at"]


def test_studio_and_keepalive_write_rotations_and_record_time(store):
    from app.session_cookies import save_rotated

    acc = store.upsert_account("tiktok", "tt", TT, proxy_url=PROXY)
    names = save_rotated(store, acc["id"], "tiktok", store.get_account_cookies(acc["id"]),
                         [{"name": "msToken", "value": "NEW", "domain": ".tiktok.com"},
                          {"name": "sid_tt", "value": "SID2", "domain": ".tiktok.com"},
                          {"name": "tt_chain_token", "value": "CH", "domain": ".tiktok.com"}], source="test")
    assert names == ["msToken", "sid_tt", "tt_chain_token"]
    assert _values(store, acc["id"])["msToken"] == "NEW" and A.health(store)[0]["session"]["rotated_at"]


# --------------------------------------------------------------------------- #
# TikTok Studio: редко и по одному аккаунту
# --------------------------------------------------------------------------- #


class StudioNode:
    def __init__(self):
        self.calls = []

    def __call__(self, args, **kw):
        self.calls.append((list(args), dict(kw["env"])))
        ids = [i for i in args[-1].split(",") if i]
        answer = {"status": "ok", "handle": "", "login_required": False,
                  "videos": {i: {"ok": False, "error": "нет чисел"} for i in ids},
                  "cookies": [{"name": "msToken", "value": f"R{len(self.calls)}", "domain": ".tiktok.com"}]}
        return subprocess.CompletedProcess(args, 0, json.dumps(answer) + "\n", "")


def _studio_setup(store, monkeypatch, labels=("a", "b")):
    monkeypatch.setenv("TIKTOK_STUDIO_PAUSE_SECONDS", "0")
    monkeypatch.setattr(C, "_handle_tries", {})
    ids = []
    for n, label in enumerate(labels):
        acc = store.upsert_account("tiktok", label, TT, proxy_url=PROXY.replace("8080", str(8080 + n)))
        store.db.execute("UPDATE accounts SET handle = ? WHERE id = ?", (label, acc["id"]))
        ids.append(acc["id"])
    monkeypatch.setattr(C, "candidates", lambda store_, accounts=None: (
        [{"kind": "service", "ref": 100 + i, "account_id": i, "video_id": f"73000000000{i:08d}",
          "published_at": (datetime.utcnow() - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")} for i in ids], 0))
    monkeypatch.setattr(C.S, "add_snapshot", lambda *a, **k: None)
    monkeypatch.setattr(C.S, "last_attempts", lambda store_: {})
    return ids


def test_studio_visits_one_account_per_pass_then_waits_its_interval(store, monkeypatch):
    a, b = _studio_setup(store, monkeypatch)
    node = StudioNode()
    first = C.collect(store, runner=node, sleep=lambda s: None)
    assert len(node.calls) == 1 and first["accounts"] == 1
    assert "один аккаунт" in first["deferred"][str(b)]
    second = C.collect(store, runner=node, sleep=lambda s: None)
    assert len(node.calls) == 2 and "не раньше" in second["deferred"][str(a)]
    third = C.collect(store, runner=node, sleep=lambda s: None)
    assert len(node.calls) == 2 and set(third["deferred"]) == {str(a), str(b)}
    next_at = datetime.strptime(_row(store, a)["studio_next_at"], "%Y-%m-%d %H:%M:%S")
    hours = (next_at - datetime.utcnow()).total_seconds() / 3600
    assert 12 * 0.75 - 0.1 <= hours <= 12 * 1.25 + 0.1
    # Ротации из сессии Studio — обратно аккаунту; прокси и профиль — аккаунта.
    args, env = node.calls[0]
    assert _values(store, a)["msToken"] == "R1" and env["TT_STUDIO_PROXY"] == PROXY
    assert env["TT_STUDIO_PROFILE"].endswith(str(a)) and "s3cret" not in " ".join(args)


def test_studio_skip_reauth_and_pace_setting(store, monkeypatch):
    a, b = _studio_setup(store, monkeypatch)
    A.set_session_settings(store, a, {"studio_skip": True})
    store.db.execute("UPDATE accounts SET session_state = 'needs_reauth' WHERE id = ?", (b,))
    node = StudioNode()
    out = C.collect(store, runner=node, sleep=lambda s: None)
    assert not node.calls and "хрупкий" in out["deferred"][str(a)] and "вылетел" in out["deferred"][str(b)]
    # Вручную (кнопка владельца): вылетевший — можно, хрупкий — никогда.
    out = C.collect(store, runner=node, force=True, sleep=lambda s: None)
    assert len(node.calls) == 1 and node.calls[0][1]["TT_STUDIO_PROXY"].endswith(":8081")
    assert C.save_pace(store, {"account_interval_hours": 24})["account_interval_hours"] == 24
    with pytest.raises(ValueError):
        C.save_pace(store, {"account_interval_hours": 0.5})


def test_live_studio_session_counts_as_a_keepalive_visit(store, monkeypatch):
    (a,) = _studio_setup(store, monkeypatch, labels=("a",))
    planned = (datetime.utcnow() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
    store.db.execute("UPDATE accounts SET keepalive_next_at = ? WHERE id = ?", (planned, a))

    class Alive(StudioNode):
        def __call__(self, args, **kw):
            proc = super().__call__(args, **kw)
            data = json.loads(proc.stdout)
            data["videos"] = {k: {"ok": True, "insight": {}} for k in data["videos"]}
            return subprocess.CompletedProcess(args, 0, json.dumps(data), "")

    monkeypatch.setattr(C.S, "parse_insight", lambda raw: {"views": 1})
    C.collect(store, runner=Alive(), sleep=lambda s: None)
    row = _row(store, a)
    assert row["session_state"] == "ok" and row["session_ok_at"]
    assert row["keepalive_next_at"] > planned  # плановый заход браузера не идёт следом за Studio


# --------------------------------------------------------------------------- #
# «Войти в браузере сервиса»
# --------------------------------------------------------------------------- #


class FakeStdout:
    def __init__(self):
        self.q: queue.Queue = queue.Queue()

    def readline(self):
        return self.q.get(timeout=10)


class FakeStdin:
    def __init__(self, proc):
        self.proc = proc
        self.buffer = ""

    def write(self, text):
        self.buffer += text
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            self.proc.on_command(json.loads(line))

    def flush(self):
        pass


class FakeNodeProcess:
    """Как node/browser-login.cjs: кадр, страница, cookie по запросу, закрытие."""

    def __init__(self, args, env, cookies):
        self.args, self.env, self.cookies = args, env, cookies
        self.commands = []
        self.stdout, self.stderr = FakeStdout(), FakeStdout()
        self.stdin = FakeStdin(self)
        self.returncode = None
        self.stderr.q.put("")
        self._emit({"t": "ready"})
        self._emit({"t": "page", "url": "https://www.tiktok.com/login", "title": "Вход"})
        self._emit({"t": "frame", "seq": 1, "data": "AAAA", "w": 1024, "h": 576})

    def _emit(self, event):
        self.stdout.q.put(json.dumps(event) + "\n")

    def on_command(self, cmd):
        self.commands.append(cmd)
        if cmd["t"] == "cookies":
            self._emit({"t": "cookies", "cookies": self.cookies(), "version": "",
                        "userAgent": CHROME_131.replace("Chrome/", "HeadlessChrome/"), "url": "https://www.tiktok.com/"})
        elif cmd["t"] == "close":
            self._emit({"t": "closed"})
            self.returncode = 0
            self.stdout.q.put("")

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def terminate(self):
        self.returncode = -15
        self.stdout.q.put("")

    kill = terminate


class FakeDisplay:
    def __init__(self):
        self.stopped = False

    def start(self):
        return ":99"

    def stop(self):
        self.stopped = True


def test_browser_login_saves_profile_cookies_and_real_ua(store, monkeypatch, caplog):
    monkeypatch.setenv("SERVICE_CHROMIUM_VERSION", "131.0.6778.85")
    acc = store.create_browser_account("tiktok", "fresh", PROXY)
    jar = {"items": [{"name": "ttwid", "value": "guest", "domain": ".tiktok.com"}]}
    started = []

    def popen(args, **kw):
        proc = FakeNodeProcess(args, kw["env"], lambda: jar["items"])
        started.append(proc)
        return proc

    lock = threading.Lock()
    display = FakeDisplay()
    caplog.set_level(logging.INFO)
    session = BL.LoginSession(store, acc["id"], popen=popen, display=display, lock=lock)
    monkeypatch.setattr(BL, "LoginSession", lambda store_, account_id: session)
    status = BL.start(store, acc["id"], check_ip=False)
    proc = started[0]
    assert status["platform"] == "tiktok" and lock.locked()
    assert proc.env["BL_PROXY"] == PROXY and proc.env["DISPLAY"] == ":99"
    config = json.loads(proc.env["BL_CONFIG"])
    assert config["url"] == BL.LOGIN_URLS["tiktok"] and not config["headless"] and not config["userAgent"]
    assert not any("s3cret" in a for a in proc.args)

    frame = session.frame(after=0, wait=2)
    assert frame["data"] == "AAAA" and frame["seq"] == 1 and session.state == "running"
    assert session.frame(after=1, wait=0).get("data") is None

    sent = session.send([{"t": "text", "text": "пароль-владельца"}, {"t": "mouse", "kind": "down", "x": 2, "y": 0.5},
                         {"t": "eval", "code": "alert(1)"}, {"t": "press", "key": "Enter"}])
    assert sent == 3 and {"t": "eval", "code": "alert(1)"} not in proc.commands
    assert proc.commands[1] == {"t": "mouse", "kind": "down", "x": 1.0, "y": 0.5, "button": "left"}

    early = session.finish()  # входа ещё нет — окно остаётся
    assert not early["saved"] and session.state == "running" and BL.current(acc["id"]) is session

    jar["items"] = [{"name": "sessionid", "value": "LIVE", "domain": ".tiktok.com", "httpOnly": True},
                    {"name": "msToken", "value": "M", "domain": ".tiktok.com"},
                    {"name": "SID", "value": "x", "domain": ".google.com"}]
    out = session.finish()
    assert out["saved"] and session.state == "saved" and not lock.locked() and display.stopped
    row = _row(store, acc["id"])
    assert row["session_method"] == "browser" and row["ua_source"] == "service_browser"
    assert row["user_agent"] == CHROME_131 and row["session_state"] == "ok"  # без «HeadlessChrome»
    assert _values(store, acc["id"]) == {"sessionid": "LIVE", "msToken": "M"}  # только домен площадки
    # Засев профиля под этот вход: первый же заход браузера профиль не сотрёт.
    _folder, _seed, reseed = K.prepare_profile(acc["id"], row["cookies_set_at"], CHROME_131)
    assert not reseed
    assert A.service_browser_ua(store) == CHROME_131
    logs = caplog.text
    assert "LIVE" not in logs and "s3cret" not in logs and "пароль-владельца" not in logs
    assert BL.current(acc["id"]) is None and BL.status(acc["id"])["state"] == "saved"


def test_browser_login_refuses_without_allowed_address_and_when_busy(store):
    bare = store.create_browser_account("tiktok", "bare")
    with pytest.raises(A.AccountProxyMissing):
        BL.LoginSession(store, bare["id"], popen=lambda *a, **k: None, display=FakeDisplay(),
                        lock=threading.Lock()).start(check_ip=False)
    acc = store.create_browser_account("tiktok", "busy", PROXY)
    held = threading.Lock()
    held.acquire()
    monkey = BL.LOCK_WAIT_SECONDS
    BL.LOCK_WAIT_SECONDS = 0.05
    try:
        with pytest.raises(BL.LoginBusy):
            BL.LoginSession(store, acc["id"], popen=lambda *a, **k: None, display=FakeDisplay(),
                            lock=held).start(check_ip=False)
    finally:
        BL.LOCK_WAIT_SECONDS = monkey


def test_virtual_display_only_stops_its_own_process(tmp_path):
    class Proc:
        def __init__(self):
            self.terminated = False

        def poll(self):
            return None if not self.terminated else 0

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

    made = []

    def popen(args, **kw):
        made.append(args)
        (tmp_path / "X90").touch()
        return Proc()

    display = BL.VirtualDisplay(popen=popen, which=lambda name: "/usr/bin/Xvfb", socket_dir=tmp_path)
    assert display.start(wait_seconds=1) == ":90"
    assert made[0][:2] == ["/usr/bin/Xvfb", ":90"] and "-nolisten" in made[0]
    proc = display.proc
    display.stop()
    assert proc.terminated
    assert BL.VirtualDisplay(which=lambda name: None).start() == ""  # нет Xvfb — без окна


def test_browser_login_api_is_owner_only(tmp_path, monkeypatch):
    from test_api_pipeline import _client

    client, store_ = _client(tmp_path, monkeypatch)
    acc = store_.upsert_account("tiktok", "tt", TT, proxy_url=PROXY)
    agent = {"Authorization": "Bearer agent-token"}
    for method, path in (("get", "/api/accounts/session-health"), ("post", f"/api/accounts/{acc['id']}/browser-login"),
                         ("get", f"/api/accounts/{acc['id']}/browser-login/frame"),
                         ("post", f"/api/accounts/{acc['id']}/browser-login/finish"),
                         ("put", f"/api/accounts/{acc['id']}/session-settings")):
        kwargs = {"json": {}} if method in ("post", "put") else {}
        assert getattr(client, method)(path, headers=agent, **kwargs).status_code == 403, path
    health = client.get("/api/accounts/session-health").json()
    assert health[0]["label"] == "tt" and "s3cret" not in json.dumps(health)
    assert client.post(f"/api/accounts/{acc['id']}/browser-login/input", json={"events": []}).status_code == 409
    assert client.get(f"/api/accounts/{acc['id']}/browser-login").json()["state"] in ("idle", "saved", "cancelled")
    monkeypatch.setenv("ACCOUNT_PROXY_FALLBACK", "")
    bare = store_.upsert_account("tiktok", "bare", TT)
    refused = client.post(f"/api/accounts/{bare['id']}/browser-login", json={"check_ip": False})
    assert refused.status_code == 409 and "нет своего прокси" in refused.json()["detail"]
