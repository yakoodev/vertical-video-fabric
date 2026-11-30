import json

from app.cookies import (
    CookieRecord,
    cookies_to_jsonable,
    dedupe_cookies,
    parse_cookie_input,
    required_cookie_status,
    tiktok_caption,
    to_cookie_header,
    to_cookie_header_for_host,
)


def test_json_export_with_every_cookie_twice_is_deduplicated():
    """29.11 экспорт «для скачивания»: каждая cookie дважды. Повтор — то же имя + домен + путь; последняя побеждает,
    одноимённые cookie разных доменов (youtube.com / google.com) остаются обе."""
    jar = [{"name": "SID", "value": "y", "domain": ".youtube.com"}, {"name": "SID", "value": "g", "domain": ".google.com"},
           {"name": "PREF", "value": "old", "domain": ".youtube.com"}]
    cookies = parse_cookie_input(json.dumps(jar + jar + [{"name": "PREF", "value": "new", "domain": ".YouTube.com"}]),
                                 "youtube")
    assert [(c.name, c.domain, c.value) for c in cookies] == [
        ("SID", ".youtube.com", "y"), ("SID", ".google.com", "g"), ("PREF", ".YouTube.com", "new")]
    header = to_cookie_header_for_host(cookies, "studio.youtube.com")
    assert header == "SID=y; PREF=new"


def test_netscape_duplicates_and_path_are_part_of_the_key():
    text = "\n".join([
        ".youtube.com\tTRUE\t/\tTRUE\t1830519386\tSID\tv1",
        ".youtube.com\tTRUE\t/\tTRUE\t1830519386\tSID\tv1",
        ".youtube.com\tTRUE\t/tv\tTRUE\t1830519386\tSID\tv2",
    ])
    assert [(c.path, c.value) for c in parse_cookie_input(text, "youtube")] == [("/", "v1"), ("/tv", "v2")]


def test_stored_jar_with_duplicates_is_read_and_rewritten_without_them(tmp_path):
    from app.crypto import CookieCipher
    from app.db import Database
    from app.store import AppStore

    db = Database(tmp_path / "app.sqlite")
    db.init()
    store = AppStore(db, CookieCipher(tmp_path / "secret.key"))
    acc = store.upsert_account("youtube", "dl", "SID=1; HSID=2; SSID=3; APISID=4; SAPISID=5")
    # Банка, сохранённая до 30.11, — с повторами.
    doubled = [CookieRecord(n, v, ".youtube.com") for n, v in (("SID", "1"), ("SAPISID", "5"))] * 2
    db.execute("UPDATE accounts SET encrypted_cookies = ?, cookie_count = 4 WHERE id = ?",
               (store.cipher.encrypt_json(cookies_to_jsonable(doubled)), acc["id"]))
    assert [c.name for c in store.get_account_cookies(acc["id"])] == ["SID", "SAPISID"]
    assert store.dedupe_account_cookies(acc["id"]) == 2
    assert store.dedupe_account_cookies(acc["id"]) == 0
    raw = store.cipher.decrypt_json(db.query_one("SELECT encrypted_cookies FROM accounts WHERE id = ?",
                                                 (acc["id"],))["encrypted_cookies"])
    assert len(raw) == 2 and store.get_account(acc["id"])["cookie_count"] == 2
    assert dedupe_cookies([]) == []


def test_parse_raw_cookie_header():
    cookies = parse_cookie_input("Cookie: SID=a; HSID=b; SSID=c; APISID=d; SAPISID=e", "youtube")
    assert [cookie.name for cookie in cookies] == ["SID", "HSID", "SSID", "APISID", "SAPISID"]
    assert to_cookie_header(cookies) == "SID=a; HSID=b; SSID=c; APISID=d; SAPISID=e"
    ok, missing = required_cookie_status("youtube", cookies)
    assert ok
    assert missing == []


def test_parse_raw_cookie_header_deduplicates_using_latest_value():
    raw = "\n".join(
        [
            "Cookie: SID=old; HSID=old; SAPISID=old",
            "Cookie: SID=new; APISID=new; SAPISID=new; SSID=new",
        ]
    )

    cookies = parse_cookie_input(raw, "youtube")

    assert to_cookie_header(cookies) == "SID=new; HSID=old; SAPISID=new; APISID=new; SSID=new"


def test_parse_netscape_cookie():
    raw = ".tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsessionid\tabc\n"
    cookies = parse_cookie_input(raw, "tiktok")
    assert cookies[0].domain == ".tiktok.com"
    assert cookies[0].expires == 2147483647
    ok, missing = required_cookie_status("tiktok", cookies)
    assert ok
    assert missing == []


def test_cookie_header_for_host_filters_domains():
    raw = "\n".join(
        [
            ".youtube.com\tTRUE\t/\tTRUE\t2147483647\tSID\tyoutube",
            ".google.com\tTRUE\t/\tTRUE\t2147483647\tSID\tgoogle",
        ]
    )
    cookies = parse_cookie_input(raw, "youtube")
    assert to_cookie_header_for_host(cookies, "studio.youtube.com") == "SID=youtube"
    assert to_cookie_header_for_host(cookies, "accounts.google.com") == "SID=google"


def test_tiktok_caption_truncates():
    caption = tiktok_caption("t", "x" * 3000)
    assert caption.startswith("t\n\n")
    assert len(caption) == 2200
