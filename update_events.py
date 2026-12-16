# -*- coding: utf-8 -*-
"""こぎの岩手カレンダー（公開されている予定表）を読み込み、
ページ用のデータ events.js を作り直すプログラム。

使い方:  python3 update_events.py
"""
import datetime as dt
import html
import json
import os
import re
import csv
import io
import urllib.request

ICS_URL = "https://calendar.google.com/calendar/ical/cogi.kaicho%40gmail.com/public/basic.ics"
YEARS_AHEAD = 2          # くり返しの予定（終わりの日なし）を何年先まで広げるか
LONG_DAYS = 7            # これより長い催しは「開催中」の欄にまとめる
HERE = os.path.dirname(os.path.abspath(__file__))
# PRポスターの掲載リスト（管理ページから登録される表）と、画像の置き場所
PR_SHEET_CSV = "https://docs.google.com/spreadsheets/d/10iuqi1d0BR9yIMw1y1uaMunoPc6R9lTSIFxFXn_ldGA/export?format=csv"
PR_IMAGE_URL = "https://drive.google.com/uc?export=download&id=%s"

# カレンダーの市町村別カラー
C_RED, C_FLAMINGO, C_BLUE, C_YELLOW = "#D50000", "#E67C73", "#039BE5", "#F6BF26"
C_GREEN, C_ORANGE, C_GRAY, C_PURPLE, C_INDIGO = "#0B8043", "#F4511E", "#616161", "#8E24AA", "#3F51B5"
COLORS = {"盛岡市": C_RED, "滝沢市": C_GREEN, "遠野市": C_GRAY, "紫波町": C_PURPLE}
for m in ["花巻市", "北上市", "金ケ崎町", "西和賀町"]:
    COLORS[m] = C_FLAMINGO
for m in ["洋野町", "久慈市", "野田村", "普代村", "田野畑村", "岩泉町", "宮古市", "山田町",
          "大槌町", "釜石市", "大船渡市", "陸前高田市"]:
    COLORS[m] = C_BLUE
for m in ["矢巾町", "二戸市", "一戸町", "軽米町", "九戸村"]:
    COLORS[m] = C_YELLOW
for m in ["一関市", "平泉町"]:
    COLORS[m] = C_ORANGE
for m in ["奥州市", "雫石町", "八幡平市", "住田町", "岩手町", "葛巻町"]:
    COLORS[m] = C_INDIGO
DEFAULT_COLOR = "#6B4F4F"
ALIASES = {"金ヶ崎町": "金ケ崎町", "陸前高田": "陸前高田市"}
# 岩手県の33市町村（しぼり込みと色分けに使う）
OFFICIAL = ["盛岡市", "宮古市", "大船渡市", "花巻市", "北上市", "久慈市", "遠野市", "一関市", "陸前高田市",
            "釜石市", "二戸市", "八幡平市", "奥州市", "滝沢市", "雫石町", "葛巻町", "岩手町", "紫波町",
            "矢巾町", "西和賀町", "金ケ崎町", "平泉町", "住田町", "大槌町", "山田町", "岩泉町", "田野畑村",
            "普代村", "軽米町", "野田村", "九戸村", "洋野町", "一戸町"]
# 昔の書き方・地区名 → 市町村
AREA_ALIASES = {"金ヶ崎町": "金ケ崎町", "陸前高田": "陸前高田市", "久慈": "久慈市", "大船渡": "大船渡市",
                "譜代村": "普代村", "滝沢村": "滝沢市", "石鳥谷": "花巻市", "石鳥谷町": "花巻市",
                "種市町": "洋野町", "一関町": "一関市", "盛岡駅": "盛岡市", "安比": "八幡平市"}


def area_of(text):
    """【】の中身から市町村を見つける。見つからなければ空。"""
    t = AREA_ALIASES.get(text, text)
    for m in OFFICIAL:
        if t.startswith(m):
            return m
    for k, v in AREA_ALIASES.items():
        if t.startswith(k):
            return v
    return ""


def split_title(summary):
    """「有料【盛岡市】氷の世界」→ (接頭辞, 【】の中身, 市町村, イベント名)"""
    rest, tags = summary, []
    while True:
        m = re.match(r"\s*([^【]*?)\s*【([^】]+)】(.*)", rest)
        if not m:
            break
        before, inner, after = m.groups()
        if before:
            tags.append(before)
        area = area_of(inner)
        if area or not re.match(r"\s*[^【]*?【", after):
            tag = " ".join(t for t in tags if t).strip()
            return tag, inner.strip(), area, after.strip()
        tags.append(inner)   # 【中止】など、場所ではない【】
        rest = after
    return " ".join(tags).strip(), "", "", rest.strip()

POSTER_KEYS = ("ポスター", "チラシ", "画像")   # 説明文のこの項目は、ポスター画像として扱う
WD = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
JST = dt.timezone(dt.timedelta(hours=9))
URL_RE = re.compile(r"https?://[^\s<>\"'　）】」]+")


def unesc(s):
    out, i = [], 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            n = s[i + 1]
            out.append("\n" if n in "nN" else n)
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def to_text(desc):
    """説明文のHTMLをふつうの文章に直す。"""
    def link(m):
        href, text = html.unescape(m.group(1)), re.sub(r"<[^>]+>", "", m.group(2))
        return text if "http" in text else "%s %s" % (text, href)
    s = re.sub(r'<a\s[^>]*?href="([^"]*)"[^>]*>(.*?)</a>', link, desc, flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ")
    return "\n".join(l.strip() for l in s.split("\n"))


def parse_date(params, val):
    """(日付, 時刻の文字 or '') を返す。"""
    if "VALUE=DATE" in params or len(val) == 8:
        return dt.date(int(val[:4]), int(val[4:6]), int(val[6:8])), ""
    d = dt.datetime.strptime(val[:15], "%Y%m%dT%H%M%S")
    if val.endswith("Z"):
        d = d.replace(tzinfo=dt.timezone.utc).astimezone(JST)
    return d.date(), d.strftime("%H:%M")


def read_events(raw):
    raw = raw.replace("\r\n", "\n")
    raw = re.sub(r"\n[ \t]", "", raw)
    events = []
    for block in raw.split("BEGIN:VEVENT")[1:]:
        ev = {"exdates": set()}
        for line in block.split("END:VEVENT")[0].split("\n"):
            m = re.match(r"([A-Z\-]+)((?:;[^:]*)?):(.*)", line)
            if not m:
                continue
            key, params, val = m.groups()
            if key == "DTSTART":
                ev["start"], ev["time"] = parse_date(params, val)
                ev["allday"] = ev["time"] == ""
            elif key == "DTEND":
                ev["end"], _ = parse_date(params, val)
            elif key == "EXDATE":
                for v in val.split(","):
                    ev["exdates"].add(parse_date(params, v)[0])
            elif key == "RECURRENCE-ID":
                ev["recid"] = parse_date(params, val)[0]
            elif key in ("SUMMARY", "DESCRIPTION", "LOCATION"):
                ev[key.lower()] = unesc(val)
            elif key in ("UID", "RRULE", "STATUS"):
                ev[key.lower()] = val
        if "start" in ev and ev.get("status") != "CANCELLED":
            events.append(ev)
    return events


def nth_weekday(year, month, wd, n):
    if n > 0:
        d = dt.date(year, month, 1)
        d += dt.timedelta(days=(wd - d.weekday()) % 7 + 7 * (n - 1))
    else:
        nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
        d = nxt - dt.timedelta(days=1)
        d -= dt.timedelta(days=(d.weekday() - wd) % 7 + 7 * (-n - 1))
    return d if d.month == month else None


def occurrences(ev, lo, hi):
    """くり返しの予定を、lo〜hi の範囲の開始日に広げる。"""
    start = ev["start"]
    if "rrule" not in ev:
        return [start]
    r = dict(p.split("=", 1) for p in ev["rrule"].split(";") if "=" in p)
    freq, interval = r.get("FREQ"), int(r.get("INTERVAL", 1))
    until = parse_date("", r["UNTIL"])[0] if "UNTIL" in r else hi
    count = int(r["COUNT"]) if "COUNT" in r else None
    last = min(until, hi)
    byday = r.get("BYDAY", "").split(",") if r.get("BYDAY") else []
    out, d = [], start
    if freq == "DAILY":
        while d <= last:
            out.append(d)
            d += dt.timedelta(days=interval)
    elif freq == "WEEKLY":
        days = sorted(WD[b[-2:]] for b in byday) or [start.weekday()]
        week = start - dt.timedelta(days=start.weekday())
        while week <= last:
            for w in days:
                d = week + dt.timedelta(days=w)
                if start <= d <= last:
                    out.append(d)
            week += dt.timedelta(weeks=interval)
    elif freq == "MONTHLY":
        y, mth = start.year, start.month
        while dt.date(y, mth, 1) <= last:
            cands = []
            if byday:
                for b in byday:
                    n = int(b[:-2]) if b[:-2] else 1
                    cands.append(nth_weekday(y, mth, WD[b[-2:]], n))
            else:
                day = int(r.get("BYMONTHDAY", start.day))
                try:
                    cands.append(dt.date(y, mth, day))
                except ValueError:
                    pass
            out += [c for c in cands if c and start <= c <= last]
            mth += interval
            y, mth = y + (mth - 1) // 12, (mth - 1) % 12 + 1
    elif freq == "YEARLY":
        y = start.year
        while y <= last.year:
            try:
                d = start.replace(year=y)
                if d <= last:
                    out.append(d)
            except ValueError:
                pass
            y += interval
    else:
        out = [start]
    out.sort()
    if count:
        out = out[:count]
    return [d for d in out if d >= lo - dt.timedelta(days=60)]


def parse_fields(text, summary):
    """【日時】【場所】【公式ページ】… を項目ごとに分ける。"""
    head = re.search(r"【.+?】", summary)
    fields, cur, first = [], None, True
    for line in text.split("\n"):
        if not line:
            continue
        if first:
            first = False
            same = line.replace(" ", "") == summary.replace(" ", "")
            if same or (head and head.group(0) in line):
                continue  # 1行目はタイトルのくり返し
        m = re.match(r"【([^】]{1,30})】\s*(.*)", line)
        if m:
            cur = {"k": m.group(1), "lines": [m.group(2)]}
            fields.append(cur)
        elif cur is None:
            cur = {"k": "", "lines": [line]}
            fields.append(cur)
        else:
            cur["lines"].append(line)
    out = []
    for f in fields:
        texts, links = [], []
        for line in f["lines"]:
            urls = [u.rstrip("。、.,") for u in URL_RE.findall(line)]
            rest = URL_RE.sub("", line).strip()
            if not urls:
                if rest and not rest.startswith(("#", "＃")):
                    texts.append(rest)
                continue
            label = rest.strip("（）()：:・　 ")
            if len(label) > 14:
                texts.append(rest)
                label = ""
            for u in urls:
                if u not in [x["url"] for x in links]:
                    links.append({"url": u, "label": label})
        if texts or links:
            out.append({"k": f["k"], "t": "\n".join(texts), "u": links})
    return out


def build(raw, lo, hi):
    events = read_events(raw)
    overrides = {}
    for ev in events:
        if "recid" in ev:
            overrides.setdefault(ev.get("uid"), set()).add(ev["recid"])
    items = []
    for ev in events:
        length = max((ev.get("end", ev["start"]) - ev["start"]).days, 0)
        if ev["allday"]:
            length = max(length - 1, 0)   # 終日の予定は終了日が「翌日」になっている
        skip = set(ev["exdates"])
        if "rrule" in ev:
            skip |= overrides.get(ev.get("uid"), set())
        summary = ev.get("summary", "").strip()
        if not summary:
            continue
        tag, muni, area, name = split_title(summary)
        muni = ALIASES.get(muni, muni)
        fields = parse_fields(to_text(ev.get("description", "")), summary)
        loc = ev.get("location", "").strip()
        if loc and not any(f["k"] in ("場所", "会場") for f in fields):
            fields.insert(0, {"k": "場所", "t": loc, "u": []})
        # 【ポスター】xmas.jpg（poster フォルダのファイル名）か、画像のURL → 一覧の日付の下に大きく表示
        img, rest = "", []
        for f in fields:
            if f["k"] in POSTER_KEYS and not img:
                img = f["u"][0]["url"] if f["u"] else f["t"].split("\n")[0].strip()
                if img and not img.startswith("http"):
                    img = "poster/" + img
            else:
                rest.append(f)
        fields = rest
        for s in occurrences(ev, lo, hi):
            e = s + dt.timedelta(days=length)
            if s in skip or e < lo or s > hi:
                continue
            item = {
                "s": s.isoformat(), "e": e.isoformat(), "time": ev["time"],
                "tag": tag, "muni": muni, "area": area, "name": name,
                "color": COLORS.get(area, DEFAULT_COLOR),
                "long": length >= LONG_DAYS, "f": fields,
            }
            if img:
                item["img"] = img
            items.append(item)
    items.sort(key=lambda x: (x["s"], x["muni"], x["name"]))
    return items


def _get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=timeout).read()


def _day(text):
    """「2026-12-17」「2026/12/17」→ 日付。読めなければ None。"""
    m = re.match(r"\s*(\d{4})[-/](\d{1,2})[-/](\d{1,2})", text or "")
    return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def _key(text):
    return re.sub(r"[\s　]", "", text or "")


def apply_pr(items, today):
    """PR掲載リストを読み、掲載期間中のイベントにポスター画像を付ける。
    ここで失敗しても、イベント情報の更新は止めない。"""
    try:
        rows = list(csv.reader(io.StringIO(_get(PR_SHEET_CSV).decode("utf-8-sig"))))[1:]
    except Exception as e:
        print("PR掲載リストを読めませんでした（ポスターなしで続けます）:", e)
        return
    os.makedirs(os.path.join(HERE, "poster"), exist_ok=True)
    shown = 0
    for row in rows:
        row = (row + [""] * 6)[:6]
        _, title, start, end, file_id, status = [c.strip() for c in row]
        start, end = _day(start), _day(end)
        if not title or not start or not end or "取り下げ" in status:
            continue
        if not (start <= today <= end) or not re.match(r"^[\w-]{10,}$", file_id):
            continue
        name = "pr-%s.jpg" % file_id
        try:
            data = _get(PR_IMAGE_URL % file_id)
            if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[8:12] == b"WEBP"):
                raise ValueError("画像ではないデータが返ってきました")
            with open(os.path.join(HERE, "poster", name), "wb") as f:
                f.write(data)
        except Exception as e:
            print("PRの画像を読めませんでした:", title, e)
            continue
        _, muni, _, ev_name = split_title(title)
        want = _key(ev_name or title)
        hit = 0
        for it in items:
            if _key(it["name"]) != want or (muni and ALIASES.get(muni, muni) != it["muni"]):
                continue
            if it["e"] < start.isoformat() or it["s"] > end.isoformat():
                continue
            it["img"], it["pr"] = "poster/" + name, True
            hit += 1
        shown += 1 if hit else 0
        print("PR:", title, "→", "%d件のイベントに表示" % hit if hit else "同じ名前のイベントが見つかりません")
    print("PRポスター: 掲載中 %d件" % shown)


def fetch_calendar(tries=4):
    """カレンダーを読み込む。通信が不安定なときは少し待って読み直す。"""
    import time
    for n in range(tries):
        try:
            req = urllib.request.Request(ICS_URL, headers={"User-Agent": "Mozilla/5.0"})
            return urllib.request.urlopen(req, timeout=120).read().decode("utf-8")
        except Exception as e:
            if n == tries - 1:
                raise
            print("読み込みに失敗したので、もう一度試します:", e)
            time.sleep(15)


def write_js(path, name, data):
    with open(path, "w", encoding="utf-8") as f:
        f.write("window.%s = " % name)
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";\n")


def main():
    now = dt.datetime.now(JST)
    today = now.date()
    raw = fetch_calendar()
    items = build(raw, dt.date(2000, 1, 1), today + dt.timedelta(days=365 * YEARS_AHEAD))
    if not items:
        raise SystemExit("予定が1件も読めませんでした")
    apply_pr(items, today)

    # 月ごとのデータ（カレンダー用）: data/2026-11.json など
    months = {}
    for it in items:
        s, e = dt.date.fromisoformat(it["s"]), dt.date.fromisoformat(it["e"])
        y, m = s.year, s.month
        while (y, m) <= (e.year, e.month):
            months.setdefault("%04d-%02d" % (y, m), []).append(it)
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    os.makedirs(os.path.join(HERE, "data"), exist_ok=True)
    for key, evs in months.items():
        with open(os.path.join(HERE, "data", key + ".json"), "w", encoding="utf-8") as f:
            json.dump(evs, f, ensure_ascii=False, separators=(",", ":"))

    # 検索用の全部入りデータ（検索したときだけ読み込む）
    with open(os.path.join(HERE, "data", "all.json"), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, separators=(",", ":"))

    # これからの予定（一覧用）と、カレンダーで見られる月の範囲
    upcoming = [it for it in items if it["e"] >= today.isoformat()]
    keys = sorted(months)
    data = {"updated": now.strftime("%Y-%m-%d %H:%M"), "first": keys[0], "last": keys[-1],
            "months": keys, "munis": [m for m in OFFICIAL if any(it["area"] == m for it in items)],
            "events": upcoming}
    write_js(os.path.join(HERE, "events.js"), "IWATE_EVENTS", data)
    print("書き出しました: 全%d件（%s〜%s、%dか月分）／これから%d件（%s 時点）" % (
        len(items), keys[0], keys[-1], len(keys), len(upcoming), data["updated"]))


if __name__ == "__main__":
    main()
