# -*- coding: utf-8 -*-
"""年末年始ページの自動反映。

Museが共有フォルダに置く nenmatsu_manifest.json / nenmatsu_latest.html を読み、
前回と違うときだけ nenmatsu/index.html を置き換える。

  sync   … 新しい版を確かめて置き換える
  verify … 公開されたページの件数を確かめる
  restore… 前の版に戻したことを記録する
結果は GITHUB_OUTPUT に result=same / changed / problem で渡す。
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.request

ROOT = os.environ.get("NENMATSU_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "nenmatsu", "index.html")
STATE = os.path.join(ROOT, "tools", "nenmatsu_state.json")
LOG = os.path.join(ROOT, "tools", "nenmatsu_log.md")
DRIVE = "https://drive.google.com/uc?export=download&id="
MANIFEST_URL = os.environ.get("NENMATSU_MANIFEST_URL") or DRIVE + "16CyNq66eJDtSaPPhxwBGvGfkmr96KlK9"
HTML_URL = os.environ.get("NENMATSU_HTML_URL") or DRIVE + "1IgZZz2TBsIUlYJ-dn0WFLurfR5-HDZXm"
PUBLIC_URL = os.environ.get("NENMATSU_PUBLIC_URL") or "https://iwate.sakkorabase.com/nenmatsu/"
WAIT = int(os.environ.get("NENMATSU_WAIT", "45"))
JST = dt.timezone(dt.timedelta(hours=9))
LAST_DAY = dt.date(2027, 1, 6)   # この日を過ぎたら自動反映を止める


class Problem(Exception):
    """反映せずに知らせる内容。key は同じ知らせをくり返さないための目印。"""
    def __init__(self, key, text):
        super().__init__(text)
        self.key, self.text = key, text


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache"})
    return urllib.request.urlopen(req, timeout=60).read()


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"sha256": "", "count": 0, "problem": ""}


def save_state(state):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")


def log(result, count, note):
    new = not os.path.exists(LOG)
    with open(LOG, "a", encoding="utf-8") as f:
        if new:
            f.write("# 年末年始ページ 反映ログ\n\n| 日時 | 結果 | 件数 | メモ |\n|---|---|---|---|\n")
        f.write("| %s | %s | %s | %s |\n" % (
            dt.datetime.now(JST).strftime("%Y-%m-%d %H:%M"), result, count, note.replace("|", "／").replace("\n", " ")))
    print(result, count, note)


def output(**kw):
    path = os.environ.get("GITHUB_OUTPUT")
    for k, v in kw.items():
        print("%s=%s" % (k, v))
        if path:
            with open(path, "a", encoding="utf-8") as f:
                f.write("%s=%s\n" % (k, v))


def read_counts(text):
    """(お店データの実際の件数, 画面に出る「掲載中」の件数)。読めなければ None。"""
    shops = None
    m = re.search(r"var SHOPS\s*=\s*", text)
    if m:
        try:
            rows, _ = json.JSONDecoder().raw_decode(text, m.end())
            if all(len(r) >= 7 and re.fullmatch(r"[oxs?]{8}", r[3]) for r in rows):
                shops = len(rows)
        except (ValueError, TypeError):
            pass
    m = re.search(r"<b>(\d+)件</b>\s*掲載中", text)
    return shops, int(m.group(1)) if m else None


def fetch():
    """2つのファイルを読む。入れ替えの途中に当たることがあるので、合わなければ少し待って読み直す。"""
    error = None
    for n in range(3):
        if n:
            time.sleep(WAIT)
        try:
            man = json.loads(get(MANIFEST_URL).decode("utf-8-sig"))
            want, count = str(man["sha256"]).lower(), int(man["count"])
        except Exception as e:
            error = Problem("fetch", "管理ファイルを読めませんでした（%s）" % type(e).__name__)
            continue
        if want == load_state()["sha256"]:
            return want, count, None
        try:
            body = get(HTML_URL)
        except Exception as e:
            error = Problem("fetch", "ページのファイルを読めませんでした（%s）" % type(e).__name__)
            continue
        if hashlib.sha256(body).hexdigest() == want:
            return want, count, body
        error = Problem("hash:" + want, "ページのファイルと管理ファイルの組み合わせが合いません")
    raise error


def check(count, body, state):
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        raise Problem("broken", "ページの文字が読めません")
    if not text.rstrip().lower().endswith("</html>"):
        raise Problem("broken", "ページが途中で切れています")
    shops, shown = read_counts(text)
    if shops is None or shown is None:
        raise Problem("format", "ページの作りが変わっていて件数を数えられません")
    if not shops == shown == count:
        raise Problem("count:%s:%s:%s" % (count, shops, shown),
                      "件数が合いません（管理ファイル%d・お店データ%d・画面の表示%d）" % (count, shops, shown))
    if count < state["count"] and os.environ.get("ALLOW_DECREASE") != "true":
        raise Problem("decrease:%d" % count, "件数が減っています（%d件→%d件）。こぎの確認が必要です" % (state["count"], count))


def sync():
    if dt.datetime.now(JST).date() > LAST_DAY:
        return output(result="same")
    state = load_state()
    count = "-"
    try:
        sha, count, body = fetch()
        if body is not None and state.get("rejected") == sha and os.environ.get("ALLOW_DECREASE") != "true":
            return output(result="same")   # 公開後の確認で戻した版は、くり返し出さない
        if body is not None:
            check(count, body, state)
    except Problem as p:
        if state["problem"] == p.key:      # 同じ問題は最初の1回だけ知らせる
            print("前回と同じ問題が続いています:", p.text)
            return output(result="same")
        state["problem"] = p.key
        save_state(state)
        log("反映せず", count, p.text)
        return output(result="problem")
    if body is None:
        if state["problem"]:
            state["problem"] = ""
            save_state(state)
            log("復旧", count, "問題が解消しました（公開中の版のまま）")
            return output(result="recovered")
        return output(result="same")
    os.makedirs(os.path.dirname(PAGE), exist_ok=True)
    with open(PAGE, "wb") as f:
        f.write(body)
    log("反映", count, "%s件→%d件" % (state["count"], count) if state["count"] else "初回の公開")
    save_state({"sha256": sha, "count": count, "problem": ""})
    output(result="changed", count=count, sha=sha)


def verify():
    want = load_state()
    for n in range(8):
        if n:
            time.sleep(WAIT)
        try:
            body = get(PUBLIC_URL + "?v=%s-%d" % (want["sha256"][:12], n))
            shops, shown = read_counts(body.decode("utf-8"))
            print("公開ページの件数:", shops, shown)
            if shops == shown == want["count"] and hashlib.sha256(body).hexdigest() == want["sha256"]:
                return print("公開ページを確認できました")
        except Exception as e:
            print("公開ページを読めません:", e)
    raise SystemExit("公開ページの件数を確認できませんでした")


def restore(bad_sha, bad_count):
    state = load_state()     # 前の版の記録に戻っている
    state["rejected"], state["problem"] = bad_sha, ""
    save_state(state)
    log("前の版に戻した", state["count"] or "-", "%s件版の公開を確認できなかったため" % bad_count)


if __name__ == "__main__":
    {"sync": sync, "verify": verify, "restore": restore}[sys.argv[1]](*sys.argv[2:])
