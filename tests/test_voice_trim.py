"""voice_trim (app/voice_trim.py): паразиты, фальстарты и паузы живой записи → список вырезов; со сценарием и без."""

from __future__ import annotations

from app.voice_trim import align_to_script, plan_trim, script_tokens


def _words(spec: str, start: float = 0.5, gap: float = 0.1, length: float = 0.3) -> list[dict]:
    """«слово слово |1.2 слово» — «|секунды» вставляет паузу перед следующим словом."""
    out, t = [], start
    pause = 0.0
    for token in spec.split():
        if token.startswith("|"):
            pause = float(token[1:])
            continue
        t += pause
        pause = 0.0
        out.append({"word": token, "start": round(t, 3), "end": round(t + length, 3)})
        t += length + gap
    return out


def _cut_words(result: dict, words: list[dict]) -> list[str]:
    """Какие слова целиком попали в рекомендованные вырезы."""
    gone = []
    for w in words:
        mid = (w["start"] + w["end"]) / 2
        if any(c["start"] <= mid <= c["end"] for c in result["cuts"]):
            gone.append(w["word"])
    return gone


def test_fillers_are_cut_and_real_words_stay():
    words = _words("Сегодня э я расскажу |0.3 ну |0.3 как бы про деньги короче всё")
    res = plan_trim(words, 8.0, pauses=False)
    gone = _cut_words(res, words)
    assert gone == ["э", "ну", "как", "бы", "короче"]
    kinds = {it["kind"] for it in res["items"]}
    assert kinds == {"filler"}
    assert res["saved_sec"] > 0 and res["after_sec"] < res["before_sec"]


def test_false_starts_without_script_keep_last_take():
    words = _words("я пошёл в я пошёл в магазин и купил мага магазин хлеб я я я рад")
    res = plan_trim(words, 10.0, pauses=False, fillers=False)
    gone = _cut_words(res, words)
    # Первый дубль «я пошёл в», оборванное «мага», заикание «я я» — режутся; последний дубль и «рад» остаются.
    assert gone == ["я", "пошёл", "в", "мага", "я", "я"]
    kept = [w["word"] for w in words if w["word"] not in gone or False]
    assert "магазин" in kept and "рад" in kept
    assert any(it["kind"] == "false_start" for it in res["items"])


def test_emphatic_repeats_are_not_false_starts():
    words = _words("да да да это работает")
    res = plan_trim(words, 4.0, pauses=False, fillers=False)
    assert res["cuts"] == []


def test_long_pauses_shrink_to_pad_and_edges_trimmed():
    words = _words("раз |1.5 два три |0.4 четыре", start=1.2)
    res = plan_trim(words, 9.0, fillers=False, false_starts=False, max_pause=0.6, keep_pad=0.12)
    pauses = [it for it in res["items"] if it["kind"] == "pause"]
    reasons = [it["reason"] for it in pauses]
    assert reasons[0] == "тишина до первого слова" and reasons[-1] == "тишина после последнего слова"
    mid = [it for it in pauses if it["reason"].startswith("пауза")]
    assert len(mid) == 1  # 0.4+0.1 с между «три» и «четыре» — короче порога, остаётся
    one, two = words[0], words[1]
    assert abs(mid[0]["start"] - (one["end"] + 0.12)) < 1e-6 and abs(mid[0]["end"] - (two["start"] - 0.12)) < 1e-6
    # Склейка ложится в тишину: ни один вырез не задевает слово.
    for c in res["cuts"]:
        for w in words:
            assert not (c["start"] < w["end"] - 1e-6 and c["end"] > w["start"] + 1e-6), (c, w)


def test_script_alignment_prefers_last_take():
    script = script_tokens("Я пошёл в магазин.")
    rec = ["я", "пошел", "в", "я", "пошел", "в", "магазин"]
    match = align_to_script(rec, script)
    assert match[:3] == [None, None, None] and match[3:] == [0, 1, 2, 3]


def test_script_cuts_extras_and_keeps_script_fillers():
    script = "Короче, вклад растёт каждый месяц. Это и есть сложный процент."
    words = _words("короче вклад э растёт растёт каждый месяц блин забыл это и есть сложный процент")
    res = plan_trim(words, 9.0, script, pauses=False)
    gone = _cut_words(res, words)
    # «короче» — есть в сценарии, не паразит; «э» — паразит; дубль «растёт» и «блин забыл» — не из сценария.
    assert "короче" not in gone
    assert gone == ["э", "растёт", "блин", "забыл"]
    assert res["script"]["matched"] == res["script"]["words"] and res["script"]["missing"] == []


def test_script_reports_missing_words_and_long_adlib_is_risky():
    script = "Сначала открываем приложение, потом жмём кнопку оплаты."
    words = _words("сначала открываем приложение кстати у меня тут есть одна история про кнопку потом жмём кнопку")
    res = plan_trim(words, 12.0, script, pauses=False)
    assert res["script"]["missing"] == ["оплаты"]
    risky = [it for it in res["items"] if it.get("risky")]
    assert risky and risky[0]["kind"] == "extra" and "кстати" in risky[0]["words"]
    assert "кстати" not in _cut_words(res, words)  # длинная вставка — только предложена


def test_empty_and_clean_recordings():
    assert plan_trim([], 5.0)["cuts"] == []
    words = _words("всё чисто сказано")
    res = plan_trim(words, words[-1]["end"] + 0.1, fillers=True, false_starts=True, pauses=True)
    assert all(it["kind"] == "pause" for it in res["items"])
