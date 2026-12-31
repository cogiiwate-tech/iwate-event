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
ADD = os.path.join(ROOT, "tools", "nenmatsu_tsuika.json")   # Museが止まっている間にClaudeが足すお店
DRIVE = "https://drive.google.com/uc?export=download&id="
MANIFEST_URL = os.environ.get("NENMATSU_MANIFEST_URL") or DRIVE + "16CyNq66eJDtSaPPhxwBGvGfkmr96KlK9"
HTML_URL = os.environ.get("NENMATSU_HTML_URL") or DRIVE + "1IgZZz2TBsIUlYJ-dn0WFLurfR5-HDZXm"
PUBLIC_URL = os.environ.get("NENMATSU_PUBLIC_URL") or "https://iwate.sakkorabase.com/nenmatsu/"
WAIT = int(os.environ.get("NENMATSU_WAIT", "45"))
JST = dt.timezone(dt.timedelta(hours=9))
# 岩手県の33市町村（ここにない市町村のお店は載せない）
IWATE = ["盛岡市", "宮古市", "大船渡市", "花巻市", "北上市", "久慈市", "遠野市", "一関市", "陸前高田市",
         "釜石市", "二戸市", "八幡平市", "奥州市", "滝沢市", "雫石町", "葛巻町", "岩手町", "紫波町",
         "矢巾町", "西和賀町", "金ケ崎町", "金ヶ崎町", "平泉町", "住田町", "大槌町", "山田町", "岩泉町",
         "田野畑村", "普代村", "軽米町", "野田村", "九戸村", "洋野町", "一戸町"]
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


def fix_marks(text):
    """「未確認」の印が「q」や全角「？」で書かれていたら、決まりの「?」にそろえる（2026-12-27 これで反映が止まった）。"""
    m = re.search(r"var SHOPS\s*=\s*", text)
    if not m:
        return text
    try:
        rows, end = json.JSONDecoder().raw_decode(text, m.end())
    except ValueError:
        return text
    hit = [r for r in rows if isinstance(r, list) and len(r) >= 7 and isinstance(r[3], str)
           and re.fullmatch(r"[oxs?qQ？]{8}", r[3]) and re.search(r"[qQ？]", r[3])]
    if not hit:
        return text
    for r in hit:
        r[3] = re.sub(r"[qQ？]", "?", r[3])
    print("未確認の印を「?」にそろえました:", "、".join(r[0] for r in hit))
    return text[:m.end()] + json.dumps(rows, ensure_ascii=False).replace("</", "<\\/") + text[end:]


MAX_BAD = 10     # 読めないお店がこれより多いときは、ページ全体がおかしいとみて反映しない


def readable(r):
    """1軒分のデータが決まりどおりに書かれているか。"""
    return (isinstance(r, list) and len(r) >= 7 and all(isinstance(x, str) for x in r[:6])
            and r[0].strip() != "" and re.fullmatch(r"[oxs?]{8}", r[3]) is not None)


def drop_bad(text):
    """読めないお店だけを外したページと、外したお店の名前を返す（こぎの希望。1軒の書き間違いで全部を止めない）。"""
    m = re.search(r"var SHOPS\s*=\s*", text)
    try:
        rows, end = json.JSONDecoder().raw_decode(text, m.end())
    except (AttributeError, ValueError):
        return text, []
    if not isinstance(rows, list):
        return text, []
    bad = [n for n, r in enumerate(rows) if not readable(r)]
    if not bad:
        return text, []
    if len(bad) > MAX_BAD:
        raise Problem("bad:%d" % len(bad), "読めないお店が%d軒あります。多すぎるので反映しません" % len(bad))
    names = [(str(rows[n][0]).strip() if isinstance(rows[n], list) and rows[n] else "") or "%d番目のお店" % (n + 1) for n in bad]
    keep = [r for n, r in enumerate(rows) if n not in bad]
    return text[:m.end()] + json.dumps(keep, ensure_ascii=False).replace("</", "<\\/") + text[end:], names


def set_shown(text, count, updated):
    """画面の「〇件 掲載中」と「最新更新」の日付を、実際のデータに合わせる（こぎの希望）。"""
    text = re.sub(r"<b>\d+件</b>(\s*掲載中)", lambda k: "<b>%d件</b>%s" % (count, k.group(1)), text)
    try:
        day = dt.datetime.fromisoformat(updated).astimezone(JST)
    except (TypeError, ValueError):
        print("元データの更新日を読めないので、日付はそのままにします")
        return text
    return re.sub(r"<b>\d+年\d+月\d+日</b>(\s*最新更新)",
                  lambda k: "<b>%d年%d月%d日</b>%s" % (day.year, day.month, day.day, k.group(1)), text)


def in_iwate(row):
    """岩手県のお店か。場所がはっきり県外と分かるものだけ False（空欄や「県内各地」などは残す）。"""
    area, note = row[1].strip(), str(row[6]).strip()
    if any(area.startswith(m) for m in IWATE):
        return True
    if re.match(r"(北海道|東京都|(大阪|京都)府|(?!岩手)[^\s・]{2,3}県(?!内|産|北|南|央|民|外|道|立|庁))", note):
        return False
    return not re.search(r"[市町村]$", area)


def only_iwate(text):
    """岩手県外のお店を外したページと、外したお店の名前を返す。県外がなければ元のまま。"""
    m = re.search(r"var SHOPS\s*=\s*", text)
    rows, end = json.JSONDecoder().raw_decode(text, m.end())
    out = [r[0] for r in rows if not in_iwate(r)]
    if not out:
        return text, out
    keep = [r for r in rows if in_iwate(r)]
    text = text[:m.end()] + json.dumps(keep, ensure_ascii=False).replace("</", "<\\/") + text[end:]
    text = re.sub(r"<b>\d+件</b>(\s*掲載中)", lambda k: "<b>%d件</b>%s" % (len(keep), k.group(1)), text)
    return text, out


# 同じお店が違う店名で二重に載ったもの（2026-12-29 こぎの確認ずみ）。Museの店名: 残す方の店名
SAME_SHOP = {
    "京都北白川 ラーメン魁力屋 イオンモール盛岡南店": "ラーメン魁力屋 イオンモール盛岡南店",
    "山見の里菓子司 丸中": "菓子司 丸中",
    # 2026-12-31 こぎの確認ずみ
    "純米濃厚味噌ラーメンばんがり": "純米濃厚味噌ラーメン ばんがり",
    "イオンモール盛岡南": "イオンモール盛岡南（専門店街・レストラン街）",
}


def drop_same(text):
    """二重に載ったお店の片方を外す。残す方がページにあるときだけ外す。"""
    m = re.search(r"var SHOPS\s*=\s*", text)
    rows, end = json.JSONDecoder().raw_decode(text, m.end())
    have = {r[0] for r in rows}
    keep = [r for r in rows if SAME_SHOP.get(r[0]) not in have]
    if len(keep) == len(rows):
        return text, 0
    text = text[:m.end()] + json.dumps(keep, ensure_ascii=False).replace("</", "<\\/") + text[end:]
    return re.sub(r"<b>\d+件</b>(\s*掲載中)", lambda k: "<b>%d件</b>%s" % (len(keep), k.group(1)), text), len(rows) - len(keep)


def add_shops(text):
    """nenmatsu_tsuika.json のお店を足したページと、足した軒数を返す。同じ店名がすでにあれば足さない（Museの方を使う）。
    「前の説明」が付いたお店は、Museの説明がその古い内容のままの間だけ、新しい内容に置きかえる。"""
    try:
        with open(ADD, encoding="utf-8") as f:
            items = json.load(f)
    except FileNotFoundError:
        return text, 0
    m = re.search(r"var SHOPS\s*=\s*", text)
    rows, end = json.JSONDecoder().raw_decode(text, m.end())
    have = {r[0] for r in rows} | {NAMES.get(r[0]) for r in rows}
    new, fixed = [], []
    for i in items:
        r = i["row"]
        if not readable(r) or not in_iwate(r):
            raise Problem("add:" + str(r[:1]), "Claudeが足すお店の書き方がおかしいです（%s）" % r[:1])
        old = [n for n, x in enumerate(rows) if x[0] == r[0] and i.get("前の説明") and x[4] == i["前の説明"]]
        if old:
            rows[old[0]] = r
            fixed.append(i)
        elif r[0] not in have:
            have.add(r[0])
            new.append(i)
    if not new and not fixed:
        return text, 0
    rows += [i["row"] for i in new]
    text = text[:m.end()] + json.dumps(rows, ensure_ascii=False).replace("</", "<\\/") + text[end:]
    text = re.sub(r"<b>\d+件</b>(\s*掲載中)", lambda k: "<b>%d件</b>%s" % (len(rows), k.group(1)), text)
    last = dt.date.fromisoformat(max(i["date"] for i in new + fixed))

    def newer(k):       # Museの更新日より後に足したときだけ、日付を新しくする
        d = max(last, dt.date(*map(int, k.group(1, 2, 3))))
        return "<b>%d年%d月%d日</b>%s" % (d.year, d.month, d.day, k.group(4))
    return re.sub(r"<b>(\d+)年(\d+)月(\d+)日</b>(\s*最新更新)", newer, text), len(new)


# 公開前に必ず入れる見た目の直し（こぎの希望）。休業日は「○」ではなく「休み」の文字で出す
RESTYLE = [
    ('<span class="lg-x">○ 休み</span>', '<span class="lg-x">休み</span>'),
    ('x:"○ 休み"', 'x:"休み"'),
    ('o:"●",x:"○"', 'o:"●",x:"休み"'),
    (".cell.sel{", ".cell.b-x .cs{font-size:12px;line-height:19.5px;white-space:nowrap}\n.cell.sel{"),
]


# コメント欄に届いた営業日（2026-12-26 こぎの確認ずみ）。Museの印がすべて「未確認」の間だけ入れる
KOE_DAYS = {
    "城華": ("xxxxxxxx", "年内は12/28が最終営業日（昼のみ）／年始は1/6（水）から営業再開"),
    "kurobei_ramen": ("oox?????", "年内は12/30まで営業／年始の営業は未確認"),
}


# 市町村が空欄のお店（2026-12-27 こぎに教わった）。Museが埋めたら、そちらを使う
AREAS = {
    "手もみ煮干し中華 のぶさん": "盛岡市", "パティスリー ア・フォン": "盛岡市", "ダイニングカフェ マップス": "盛岡市",
    "小さなごはん家 日和": "盛岡市", "晴菜（中華居酒屋）": "盛岡市",
    "kurobei_ramen": "一関市", "高橋農園食堂 かりん亭": "紫波町",
    "Bakerymaru。": "遠野市",
}
# 正式な店名に直すお店（2026-12-27 こぎの確認ずみ）。コメントの引きつぎは nenmatsu/koe.js の OLD
NAMES = {"kurobei_ramen": "らぁー麺や くろべい"}


# 説明文に書かれていない日の印を「？ 未確認」にする（2026-12-27 こぎの確認ずみ）。説明文が新しくなったら何もしない
UNSURE = {
    "中華食堂 彩々華": ([3], "12/29最終営業日／12/30休業／12/31は予約分の年末オードブル引き渡しのみ（12:00〜17:00）"),
    "天狗寿司": ([0], "12/30・31は予約のみの営業／1/1〜3休み／1/4は予約のみの営業"),
    "ジェラテリアティアーラ": ([0], "12/30・31・1/1休み／1/2〜4営業／1/5〜7休み"),
    "パティスリー ア・フォン": ([0, 1], "12/31は15時閉店／1/1・2休み／1/3は17時閉店（いずれも短縮営業）"),
    "八満食堂コレコウジツ": ([1], "12/29定休日／12/31は通常営業休み、夜22:00ごろから盛岡八幡宮で年越し＆新年屋台営業／1月の営業は未記載のため未確認"),
    "担々麺 一風亭 矢巾店（矢巾口店）": ([1], "12/29営業／12/31・1/1休み／1/2から営業（1/5も営業）"),
    "担々麺 一風亭 盛岡店（高松店）": ([1], "12/29営業／12/31・1/1休み／1/2から営業／1/5は定休日"),
}


# お店データの直し（2026-12-25 こぎの確認ずみ）。Muse側が直ったら何もしない
def fix_shops(text):
    """彩々華の12/30（休業）の印を「休み」にし、公式か確かめられない山岡家のリンクを外す。"""
    m = re.search(r"var SHOPS\s*=\s*", text)
    if not m:
        return text
    rows, end = json.JSONDecoder().raw_decode(text, m.end())
    changed = False
    for r in rows:
        if r[0] == "中華食堂 彩々華" and r[3][1] == "o" and "12/30休業" in r[4]:
            r[3], changed = r[3][0] + "x" + r[3][2:], True
        if r[0].startswith("ラーメン山岡家") and "yamoakay.pro" in r[5]:
            r[5], changed = "", True
        if r[0] == "フルールきくや 盛岡本店" and r[3][4] == "?" and "1/2営業" in r[4]:   # 2026-12-27 こぎの確認ずみ
            r[3], changed = r[3][:4] + "o" + r[3][5:], True
        if r[0].startswith("ラーメン山岡家") and r[4] == "年末年始も通常営業":   # 2026-12-27 こぎの確認ずみ
            r[4], changed = "年中無休・年末年始も通常営業", True
        if not r[1].strip() and r[0] in AREAS:
            r[1], changed = AREAS[r[0]], True
        if r[0] in KOE_DAYS and r[3] == "????????":
            (r[3], r[4]), changed = KOE_DAYS[r[0]], True
        if r[0] in UNSURE and r[4] == UNSURE[r[0]][1]:
            mark = "".join("?" if i in UNSURE[r[0]][0] else c for i, c in enumerate(r[3]))
            if mark != r[3]:
                r[3], changed = mark, True
        if r[0] in NAMES:       # ほかの直しは前の名前で探すので、店名は最後に変える
            r[0], changed = NAMES[r[0]], True
    if not changed:
        return text
    return text[:m.end()] + json.dumps(rows, ensure_ascii=False).replace("</", "<\\/") + text[end:]


DAYS = [(12, 29), (12, 30), (12, 31), (1, 1), (1, 2), (1, 3), (1, 4), (1, 5)]
DATE = r"(?:(\d{1,2})[/月])?(\d{1,2})日?"
CLOCK = r"(\d{1,2})(?::(\d{2})|時(半)?)"
# ◐の中に時間帯の補足を出すための書きかえ。1つでも入れられなければ全部やめる
NOTE_JS = [
    ("var SYM={", "var SYM={"),
    ("LABEL[st]+'</span>'", "LABEL[st]+note(s,selDate,'（','）')+'</span>'"),
    ("LABEL[c]+'\"><span", "LABEL[c]+note(s,i,'（','）')+'\"><span"),
    ("<span class=\"cs\">'+SYM[c]+'</span>", "'+(note(s,i)?'<span class=\"cs half\">'+note(s,i).replace('のみ','<br>のみ'):'<span class=\"cs\">'+SYM[c])+'</span>"),
    (".cell .cs{", ".cell .cs.half{font-size:11px;line-height:1.15;white-space:nowrap}\n.cell .cs{"),
]


def leading_days(seg):
    """「12/30・31は…」「1/1〜3は…」の先頭の日付を (日の番号の集まり, 残りの文) にする。"""
    days, month, last, pos, sep = set(), None, None, 0, ""
    while True:
        m = re.compile(DATE + r"(?![\d:時])(?:（.）)?").match(seg, pos)
        if not m or (month is None and not m.group(1)):
            break
        month = int(m.group(1) or month)
        now = (0 if month == 12 else 31) + int(m.group(2))     # 12月1日=1、1月1日=32
        days |= set(range(last, now + 1)) if sep == "〜" and last else {now}
        last, pos = now, m.end()
        s = re.compile(r"[〜・、]").match(seg, pos)
        if not s:
            break
        sep, pos = s.group(), s.end()
    return {i for i, (mo, d) in enumerate(DAYS) if (0 if mo == 12 else 31) + d in days}, seg[pos:]


def time_label(text):
    """営業の説明文から「午前のみ」などを決める。はっきり言えないときは空。"""
    text = re.sub(r"（[^）]*）", "", text)
    text = re.sub(r"午後(\d{1,2})(?=[:時])", lambda k: str(int(k.group(1)) % 12 + 12), text)
    if re.search(r"予約|受け?渡|引き渡|お渡し|テイクアウト|注文|仕込み|モーニング|未確認", text):
        return ""
    if re.search(r"午前(中)?のみ|午後(は)?休み", text):
        return "午前のみ"
    if re.search(r"午後のみ|午前(中)?(は)?休み", text):
        return "午後のみ"
    if re.search(r"(昼|昼の部|ランチ)のみ|夜(は)?休み", text):
        return "昼のみ"
    if re.search(r"(夜|夜の部)のみ", text):
        return "夜のみ"
    clock = lambda h, m, half: int(h) + (int(m) / 60 if m else 0.5 if half else 0)
    starts, ends = [], []
    for g in re.findall(CLOCK + "〜" + CLOCK, text):
        starts.append(clock(*g[:3]))
        ends.append(clock(*g[3:]))
    if not starts:
        starts = [clock(*g) for g in re.findall(CLOCK + r"(?:ごろ|頃)?(?:から|より)", text)]
        ends = [clock(*g) for g in re.findall(CLOCK + r"(?:まで|閉店|閉館)", text)]
    if starts and min(starts) >= 16:
        return "夜のみ"
    if starts and min(starts) >= 12:
        return "午後のみ"
    if ends and max(ends) <= 13:
        return "午前のみ"
    if starts and ends and min(starts) >= 10 and max(ends) <= 15:
        return "昼のみ"
    return ""


def notes(row):
    """短縮営業（s）の日だけ {日の番号: 補足}。同じ日の説明が食い違うときは付けない。"""
    parts = []
    for seg in re.split(r"[／。]", row[4]):
        days, rest = leading_days(seg.strip())
        if days:
            parts.append([days, rest])
        elif parts and re.match(CLOCK, seg.strip()):
            parts[-1][1] += "／" + seg
    found = {}
    for days, rest in parts:
        for i in days:
            if row[3][i] == "s":
                label = time_label(rest)
                if label or re.search(CLOCK, rest):     # 時間の話でない補足文は無視する
                    found.setdefault(i, set()).add(label)
    return {i: v.pop() for i, v in sorted(found.items()) if len(v) == 1 and "" not in v}


BANNER_CSS = """.boshu{display:flex;align-items:center;gap:14px;background:var(--red);color:#fff;text-decoration:none;border-radius:18px;padding:16px 20px;margin-bottom:18px;line-height:1.5}
.boshu:hover{filter:brightness(1.06)}.boshu:focus-visible{outline:3px solid var(--gold);outline-offset:3px}
.boshu .bt{flex:1;min-width:0}.boshu b{display:block;font-family:"Zen Maru Gothic",sans-serif;font-weight:900;font-size:21px}
.boshu .bs{font-size:14px;font-weight:500}.boshu .go{flex:none;background:#fff;color:#b3261e;font-weight:700;font-size:14px;border-radius:999px;padding:10px 18px}
@media(max-width:560px){.boshu{flex-wrap:wrap}.boshu .bt{flex-basis:100%}.boshu .go{width:100%;text-align:center}}
"""
BANNER = """<a class="boshu" href="/nenmatsu-oubo/"><span class="bt"><b>情報提供、まだまだ受付中！</b><span class="bs">年末年始に営業しているお店や、張り紙などがありましたら、教えてください。</span></span><span class="go">情報を送る →</span></a>
"""


def add_banner(text):
    """情報募集フォームへのバナーを、カレンダーのすぐ上に置く。"""
    spot = '<section class="calwrap"'
    if 'class="boshu"' in text:
        return text
    if text.count(spot) != 1 or text.count("</style>") != 1:
        print("募集のバナーを入れられませんでした（ページの作りが変わっています）")
        return text
    return text.replace("</style>", BANNER_CSS + "</style>").replace(spot, BANNER + spot)


def drop_notice(text):
    """ページ下の「盛岡八幡宮 初詣の交通規制メモ」は載せない（こぎの希望）。"""
    return re.sub(r'<section class="notice">(?:(?!</section>).)*?交通規制(?:(?!</section>).)*?</section>\s*', "", text, flags=re.S)


def add_koe(text):
    """お店ごとのコメント枠（みんなの声）を読み込む1行を、ページの最後に足す。"""
    tag = '<script src="koe.js"></script>'
    try:
        with open(os.path.join(ROOT, "nenmatsu", "koe.js"), encoding="utf-8") as f:
            ready = "__API__" not in f.read()      # 受け取る側の住所が入るまでは出さない
    except FileNotFoundError:
        ready = False
    if tag in text or not ready:
        return text
    return re.sub(r"(</body>\s*</html>\s*)$", lambda m: tag + m.group(1), text)


def add_notes(text):
    if "var NOTE=" in text:
        return text
    m = re.search(r"var SHOPS\s*=\s*", text)
    if not m or any(text.count(old) != 1 for old, _ in NOTE_JS):
        print("時間帯の補足を入れられませんでした（ページの作りが変わっています）")
        return text
    rows, _ = json.JSONDecoder().raw_decode(text, m.end())
    table = {n: v for n, v in enumerate(map(notes, rows)) if v}
    for old, new in NOTE_JS:
        text = text.replace(old, new)
    js = ("var NOTE=" + json.dumps(table, ensure_ascii=False) + ";\n"
          "function note(s,i,a,b){var n=NOTE[SHOPS.indexOf(s)],t=n&&n[i];return t?(a||'')+t+(b||''):''}\n")
    return text.replace("var SYM={", js + "var SYM={")


# エリアの丸いボタンを、市町村を選ぶ欄に変える（こぎの希望）。1つでも合わなければ全部やめる
AREA_SELECT = [
    ('<div class="row" id="areas"><span class="lab">エリア</span></div>',
     '<div class="areabox"><label for="area">市町村</label><select id="area"></select></div>'),
    ("var areasEl=document.getElementById('areas');\n", "var areaEl=document.getElementById('area');\n"),
    ("var areaChips=areas.map(function(a){return chip(areasEl,a,a===\"すべて\",'area',function(){selArea=a;render()})});",
     "var AREA_ORDER=" + json.dumps(IWATE, ensure_ascii=False) + ";\n"
     "function areaRank(a){var n=AREA_ORDER.indexOf(a);return a===\"すべて\"?-1:n<0?99:n}\n"
     "areas.sort(function(a,b){return areaRank(a)-areaRank(b)});\n"
     "areas.forEach(function(a){var o=document.createElement('option');o.value=a;"
     "o.textContent=a+'（'+(a===\"すべて\"?SHOPS:SHOPS.filter(function(s){return s[1]===a})).length+'件）';areaEl.appendChild(o)});\n"
     "areaEl.value=selArea;\n"
     "areaEl.addEventListener('change',function(){selArea=areaEl.value;render()});"),
    (" areaChips.forEach(function(c,i){c.setAttribute('aria-pressed',areas[i]===selArea)});\n",
     " areaEl.classList.toggle('on',selArea!==\"すべて\");\n"),
    ("</style>",
     ".areabox{display:flex;align-items:center;gap:10px}.areabox label{flex:none;font-size:14px;font-weight:700;color:var(--sub)}\n"
     "#area{flex:1;min-width:0;max-width:420px;min-height:48px;border:2px solid var(--line);border-radius:14px;padding:0 12px;font-size:16px;font-weight:700;font-family:inherit;background:var(--card);color:var(--ink);cursor:pointer}\n"
     "#area.on{border-color:var(--red)}\n</style>"),
]


def area_select(text):
    """エリアを「市町村 ▼」の選ぶ欄にする。すでに選ぶ欄ならそのまま。"""
    if '<select id="area"' in text:
        return text
    if any(text.count(old) != 1 for old, _ in AREA_SELECT):
        print("市町村を選ぶ欄に変えられませんでした（ページの作りが変わっています）")
        return text
    for old, new in AREA_SELECT:
        text = text.replace(old, new)
    return text


# スマホで横が切れず、最初の画面にカレンダーまで収まるようにする（こぎの希望）
PHONE_CSS = """<style id="phone">
html{-webkit-text-size-adjust:100%;text-size-adjust:100%}
.mini{grid-template-columns:repeat(8,minmax(0,1fr))}.card,.calwrap{min-width:0;overflow-wrap:anywhere}
@media(max-width:560px){
header{padding:14px 14px 12px}header:before{width:120px;height:120px;right:-45px;top:-45px}header:after{display:none}
.kicker{font-size:11px}h1{font-size:clamp(22px,7.4vw,32px);margin:2px 0 4px}.lead{font-size:12px;line-height:1.55}
.stats{display:grid;grid-template-columns:auto auto auto;gap:6px;margin-top:8px}.stat{padding:5px 8px;border-radius:10px;font-size:11px;min-width:0}.stat b{font-size:clamp(12px,3.7vw,15px);white-space:nowrap}
.controls{padding:8px 14px}.controls .wrap{gap:6px}input[type=search],#area{min-height:44px}
main{padding:10px 14px}
.boshu{flex-wrap:nowrap;gap:8px;padding:8px 12px;margin-bottom:10px;border-radius:12px}.boshu .bt{flex:1}.boshu b{font-size:14px}.boshu .bs{display:none}.boshu .go{width:auto;font-size:12px;padding:6px 10px;white-space:nowrap}
.calwrap{padding:10px;margin-bottom:12px;border-radius:14px}.calhead{margin-bottom:8px;flex-wrap:nowrap}.calhead h2{font-size:16px}.calhead .chip{min-height:36px;padding:4px 12px;font-size:13px;white-space:nowrap}
.cal{grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}.day{min-height:0;padding:5px 0 6px;border-radius:10px;gap:0}.day .num{font-size:22px}.day .mon,.day .dow{font-size:11px;line-height:1.3}.day .sp{font-size:10px;min-height:0;line-height:1.3}.day .cnt{font-size:11px;margin-top:0;white-space:nowrap}
.legend{gap:2px 10px;margin-top:8px;font-size:11px}
.grid{gap:10px;grid-template-columns:minmax(0,1fr)}.card{padding:12px;border-radius:14px;gap:7px}.card h2{font-size:18px}.mini{gap:3px}.sched{font-size:14px;line-height:1.65}
}
@media(max-width:350px){.cell .cs.half,.cell.b-x .cs{font-size:10px}.stat{padding:5px 6px}.stats{gap:4px}.boshu b{font-size:13px}.legend{gap:2px 7px;font-size:10px}}
</style>
"""


def phone(text):
    if '<style id="phone">' in text:
        return text
    if text.count("</head>") != 1:
        print("スマホ向けの調整を入れられませんでした（ページの作りが変わっています）")
        return text
    text = text.replace("お店の名前・場所で探す（例：ラーメン、紫波）", "お店の名前・場所で探す")
    return text.replace("</head>", PHONE_CSS + "</head>")


# 丸ごとコピーされるのを防ぐ（こぎの希望）。出どころの表示と、別のサイトに置かれたときに本物へ案内する1行
CREDIT_CSS = """<style id="mamori">.credit{font-size:13px;font-weight:700;color:#dfe3f5;margin:10px 0 0}.rights{border-top:1px solid var(--line);margin-top:12px;padding-top:12px}.rights a{color:inherit;font-weight:700}@media(max-width:560px){.credit{font-size:11px;margin-top:6px}}</style>
"""
CREDIT = '<p class="credit">調べ・まとめ：こぎの岩手カレンダー</p>'
RIGHTS = ('<div class="rights">この一覧は「こぎの岩手カレンダー」が情報を集めてまとめたものです。一覧やページを丸ごとコピーして、'
          'ほかのサイトや投稿に使うことはご遠慮ください。ページの紹介やリンクは大歓迎です。<br>'
          '© 2026 さっこらBASE ／ <a href="https://iwate.sakkorabase.com/nenmatsu/">iwate.sakkorabase.com/nenmatsu</a></div>')
CANONICAL = '<link rel="canonical" href="https://iwate.sakkorabase.com/nenmatsu/">\n'


def protect(text):
    if '<style id="mamori">' in text:
        return text
    if text.count("</head>") != 1 or text.count("</div></header>") != 1 or text.count("</div></footer>") != 1:
        print("コピー対策を入れられませんでした（ページの作りが変わっています）")
        return text
    guard = ""
    try:
        with open(os.path.join(ROOT, "tools", "mamori.html"), encoding="utf-8") as f:
            guard = f.read().replace("__HOME__", "https://iwate.sakkorabase.com/nenmatsu/")
    except FileNotFoundError:
        print("tools/mamori.html がありません")
    text = text.replace("</head>", CANONICAL + CREDIT_CSS + guard + "</head>")
    text = text.replace("</div></header>", CREDIT + "\n</div></header>")
    return text.replace("</div></footer>", RIGHTS + "</div></footer>")


# お店の名前を押すと公式の発表が開くようにし、下の「公式の発表を見る」をなくす（こぎの希望）
# 公式サイトとInstagramの両方があるお店は、名前→公式サイト、下に「Instagramを見る」だけ残す
# 名前の文字は変えない（みんなの声が店名で動くため）。矢印は見た目だけで付ける
NAME_H2 = "<h2>'+esc(s[0])+'</h2>"
NAME_JS = """function nameHtml(s){return s[5]?'<a class="shop" href="'+esc(s[5])+'" target="_blank" rel="noopener" title="公式の発表を見る（別の画面で開きます）">'+esc(s[0])+'</a>':esc(s[0])}
function srcHtml(s){return s[7]?'<div class="src"><a href="'+esc(s[7])+'" target="_blank" rel="noopener">Instagramを見る ↗</a></div>':''}
/* いつも一番下に置くお店（こぎの希望） */
var SHOP_LAST=[];
/* 並び順（こぎの希望）：個人店 → 地元で何店舗もあるお店 → 温泉・観光・施設 → 大手チェーン → スーパー・買い物・イオンの中のお店 → 居酒屋・夜だけのお店 → 休みが多いお店 → 営業日が確認できない・全部休みのお店。それぞれの中は開いている日が多い順 */
var LOCAL_MULTI=["トレンタ","焼肉冷麺やまなか家","焼肉居酒屋やまなか屋","焼肉冷麺ヤマト","焼肉冷麺 三千里","柳家","南部家敷","ぴょんぴょん舎","石窯パン工房 ミッシェル","回転鮨清次郎","回転鮨 清次郎","ナガハマコーヒー"];
var BIG_CHAIN=["ラーメン山岡家","丸源ラーメン","幸楽苑","目利きの銀次","モスバーガー","サーティーワン","シャトレーゼ","ドトール","VANSAN","鰻の成瀬","銀座に志かわ","マクドナルド","ケンタッキー","ミスタードーナツ","スターバックス","タリーズ","コメダ","すき家","吉野家","松屋","なか卯","ガスト","サイゼリヤ","ココス","ジョイフル","びっくりドンキー","デニーズ","ロイヤルホスト","ジョナサン","バーミヤン","スシロー","はま寿司","くら寿司","かっぱ寿司","丸亀製麺","はなまるうどん","CoCo壱番屋","カレーハウスCoCo壱番屋","大戸屋","やよい軒","かつや","ほっともっと","リンガーハット","天下一品","餃子の王将","大阪王将","牛角","焼肉きんぐ","安楽亭","ステーキ宮","ビッグボーイ","不二家","魚民","白木屋","笑笑","鳥貴族","串カツ田中","サーティワン","ペッパーランチ","ラーメン魁力屋","ステーキけん","しゃぶしゃぶ温野菜","カフェコムサ","カフェモロゾフ","サンマルクカフェ","RBaker"];
function startsAny(n,l){return l.some(function(k){return n.indexOf(k)===0})}
/* イオンの中にあるお店は、スーパー・買い物と同じ下のほうへ（こぎの希望） */
function inAeon(s){return /イオン(モール|タウン)/.test(s[0]+' '+(s[6]||''))}
function shopKind(s){return inAeon(s)||["スーパー","買い物"].indexOf(s[2])>=0?5:["観光","施設","温泉"].indexOf(s[2])>=0?3:startsAny(s[0],BIG_CHAIN)?4:startsAny(s[0],LOCAL_MULTI)?2:1}
/* 居酒屋と、夜だけの日が多いお店は下のほうへ（予約で入れないことが多いため。こぎの希望）。夜だけの日は「開いている日」を半分に数える */
var IZAKAYA=["喜想天外","かごのめ","鬼剣舞 アメリカンワールド店","鳥ぶら","開運橋 ほたる","開運橋ワタル","新時代","じっとこ組合","葵","〼（マス）"];
function isIzakaya(s){return /居酒屋|酒場|目利きの銀次|串カツ田中/.test(s[0])||IZAKAYA.indexOf(s[0])>=0}
function shopScore(s){var o=0,h=0,x=0,e=0,t=typeof NOTE!=='undefined'&&NOTE[SHOP_RAW.indexOf(s)]||{};for(var d in t)if(t[d]==='夜のみ')e++;s[3].split('').forEach(function(c){if(c==='o'){o++;h++}else if(c==='s')o++;else if(c==='x')x++});
 var g=SHOP_LAST.indexOf(s[0])>=0?9:o===0?8:x>o?7:isIzakaya(s)||(o>=3&&e*2>=o)?6:shopKind(s);return [g,e/2-o,x,-h]}
/* 「昼のみ」などの目印は並べ替える前の番号で付いているので、元の並びを残してそちらで探す */
var SHOP_RAW=SHOPS;
if(typeof NOTE!=='undefined')note=function(s,i,a,b){var n=NOTE[SHOP_RAW.indexOf(s)],t=n&&n[i];return t?(a||'')+t+(b||''):''};
SHOPS=SHOPS.map(function(s,i){return {s:s,k:shopScore(s).concat(i)}}).sort(function(a,b){for(var i=0;i<5;i++)if(a.k[i]!==b.k[i])return a.k[i]-b.k[i];return 0}).map(function(e){return e.s});"""
NAME_CSS = """<style id="shopname">.card h2 a.shop{color:inherit;text-decoration:underline;text-decoration-color:var(--red);text-decoration-thickness:2px;text-underline-offset:5px;display:inline-block;padding:4px 0}.card h2 a.shop:after{content:" ↗";color:var(--red);font-size:.85em}.card h2 a.shop:hover,.card h2 a.shop:active{color:var(--red)}</style>
"""


def name_link(text):
    if '<style id="shopname">' in text:
        return text
    pat = r"(?m)^function srcHtml\(s\)\{.*\}$"
    if text.count(NAME_H2) != 1 or len(re.findall(pat, text)) != 1 or text.count("</head>") != 1:
        print("お店の名前をリンクにできませんでした（ページの作りが変わっています）")
        return text
    text = re.sub(pat, lambda _: NAME_JS, text)
    text = text.replace(NAME_H2, "<h2>'+nameHtml(s)+'</h2>")
    return text.replace("</head>", NAME_CSS + "</head>")


# 住所を押すとGoogleマップが開くようにする（こぎの希望）。住所が載っていないお店は、店名と市町村で探す「地図で見る」を付ける
META_OLD = """(s[6]?'<p class="meta">'+esc(s[6])+'</p>':'')"""
MAP_JS = """function mapUrl(q){return 'https://www.google.com/maps/search/?api=1&query='+encodeURIComponent(q)}
function mapA(q,t){return '<a class="map" href="'+esc(mapUrl(q))+'" target="_blank" rel="noopener" title="Googleマップで見る（別の画面で開きます）">'+esc(t)+'</a>'}
function metaHtml(s){var name=s[0].replace(/[（）()]/g,' ').trim(),hit=0;
 var h=String(s[6]||'').split(/([・／])/).map(function(x){if(!hit&&/^(岩手県|[^0-9：:]{1,5}[市町村])/.test(x)&&/[0-9０-９]/.test(x)&&!/[:：]/.test(x)){hit=1;return mapA(name+' '+x,x)}return esc(x)}).join('');
 return (h?'<p class="meta">'+h+'</p>':'')+(hit?'':'<p class="meta">'+mapA(name+' 岩手県'+(s[1]||''),'地図で見る')+'</p>')}
"""
MAP_CSS = """<style id="maplink">.meta a.map{color:inherit;text-decoration:underline;text-decoration-color:var(--red);text-underline-offset:3px;display:inline-block;padding:5px 0}.meta a.map:before{content:"📍"}.meta a.map:hover,.meta a.map:active{color:var(--red)}</style>
"""


def map_link(text):
    if '<style id="maplink">' in text:
        return text
    if text.count(META_OLD) != 1 or text.count("function nameHtml(s)") != 1 or text.count("</head>") != 1:
        print("住所を地図へのリンクにできませんでした（ページの作りが変わっています）")
        return text
    text = text.replace(META_OLD, "metaHtml(s)").replace("function nameHtml(s)", MAP_JS + "function nameHtml(s)")
    return text.replace("</head>", MAP_CSS + "</head>")


# 市町村の横に「ジャンル」の選ぶ欄を足す。12/29〜1/5の間は「今日のお店」ボタンも出す（こぎの希望）
GENRE_EDIT = [
    ('<div class="areabox"><label for="area">市町村</label><select id="area"></select></div>',
     '<div class="areabox"><div class="pick"><label for="area">市町村</label><select id="area"></select></div>'
     '<div class="pick"><label for="genre">ジャンル</label><select id="genre"></select></div></div>'),
    ('<button class="chip" id="resetDate" type="button">すべての日</button>',
     '<span class="calbtn"><button class="chip" id="todayBtn" type="button" hidden>今日のお店</button><button class="chip" id="resetDate" type="button">すべての日</button></span>'),
    ("areaEl.addEventListener('change',function(){selArea=areaEl.value;render()});",
     "areaEl.addEventListener('change',function(){selArea=areaEl.value;render()});\n" + """var selGenre="すべて",genreEl=document.getElementById('genre');
var GENRES=["ラーメン","そば・うどん","焼肉・冷麺・じゃじゃ麺","寿司","洋食・イタリアン","食堂・そのほかの飲食","カフェ","スイーツ・パン","居酒屋","スーパー","買い物","温泉","観光・施設"];
var GENRE_OF={"ラーメン":["ラーメン"],"そば":["そば・うどん"],"蕎麦":["そば・うどん"],"うどん":["そば・うどん"],"そば・ラーメン":["そば・うどん","ラーメン"],"焼肉・冷麺":["焼肉・冷麺・じゃじゃ麺"],"じゃじゃ麺":["焼肉・冷麺・じゃじゃ麺"],"寿司":["寿司"],"イタリアン":["洋食・イタリアン"],"フレンチ":["洋食・イタリアン"],"ロシア料理":["洋食・イタリアン"],"カフェ":["カフェ"],"スイーツ・パン":["スイーツ・パン"],"スーパー":["スーパー"],"買い物":["買い物"],"温泉":["温泉"],"観光":["観光・施設"],"施設":["観光・施設"]};
/* 分類が「飲食」のお店のうち、ジャンルがはっきりしているもの */
var GENRE_NAME={"ちくりん":["ラーメン"],"うどん工房かたつむり":["そば・うどん"],"食道園":["焼肉・冷麺・じゃじゃ麺"],"じゃじゃおいけん 盛岡HITONOKI":["焼肉・冷麺・じゃじゃ麺"],"VANSAN盛岡西青山店":["洋食・イタリアン"],"VANSAN矢巾SC店":["洋食・イタリアン"],"VANSAN北上常盤台店":["洋食・イタリアン"],"JAY'S PIZZA":["洋食・イタリアン"],"燦々（さんさん）":["スイーツ・パン"],"はなむけ（盛岡バスセンター）":["スイーツ・パン"],"味橋屋":["スイーツ・パン"]};
function genreOf(s){if(isIzakaya(s))return ["居酒屋"].concat(s[2]==="焼肉・冷麺"?["焼肉・冷麺・じゃじゃ麺"]:[]);return GENRE_NAME[s[0]]||GENRE_OF[s[2]]||["食堂・そのほかの飲食"]}
["すべて"].concat(GENRES).forEach(function(a){var o=document.createElement('option');o.value=a;genreEl.appendChild(o)});
genreEl.value=selGenre;genreEl.addEventListener('change',function(){selGenre=genreEl.value;render()});
/* もう片方で選んだ条件に合わせて、一覧の件数を出しなおす */
function recount(el,hit){[].forEach.call(el.options,function(o){var n=SHOPS.filter(function(s){return hit(s,o.value)}).length;o.textContent=o.value+'（'+n+'件）';o.disabled=!n&&o.value!==el.value&&o.value!=="すべて"})}
function inArea(s,a){return a==="すべて"||s[1]===a}
function inGenre(s,g){return g==="すべて"||genreOf(s).indexOf(g)>=0}
(function(){var t=new Date(Date.now()+9*36e5),k=(t.getUTCMonth()+1)+'/'+t.getUTCDate(),i=-1;if(/^202[67]$/.test(t.getUTCFullYear()))DATES.forEach(function(d,n){if(d[0]===k)i=n});if(i<0)return;var b=document.getElementById('todayBtn');b.hidden=false;b.onclick=function(){selDate=i;render()}})();"""),
    (' areaEl.classList.toggle(\'on\',selArea!=="すべて");\n',
     ' areaEl.classList.toggle(\'on\',selArea!=="すべて");genreEl.classList.toggle(\'on\',selGenre!=="すべて");\n'
     ' recount(areaEl,function(s,a){return inArea(s,a)&&inGenre(s,selGenre)});recount(genreEl,function(s,g){return inGenre(s,g)&&inArea(s,selArea)});\n'),
    ('   if(selArea!=="すべて"&&s[1]!==selArea)return false;\n',
     '   if(selArea!=="すべて"&&s[1]!==selArea)return false;\n   if(!inGenre(s,selGenre))return false;\n'),
]
GENRE_CSS = """<style id="genrecss">.areabox{gap:16px}.pick{display:flex;align-items:center;gap:10px;flex:1;min-width:0}#genre{flex:1;min-width:0;max-width:420px;min-height:48px;border:2px solid var(--line);border-radius:14px;padding:0 12px;font-size:16px;font-weight:700;font-family:inherit;background:var(--card);color:var(--ink);cursor:pointer}#genre.on{border-color:var(--red)}.calbtn{display:flex;gap:6px;flex:none}#todayBtn{background:var(--red);border-color:var(--red);color:#fff}#todayBtn[hidden]{display:none}
@media(max-width:560px){.areabox{gap:8px}.pick{display:block}.pick label{display:block;font-size:11px;line-height:1.4;margin:0 0 1px 4px}.pick select{width:100%;padding:0 6px;font-size:16px}#genre{min-height:44px}.calhead .calbtn .chip{padding:4px 9px;font-size:12px}}</style>
"""


def genre_select(text):
    if '<style id="genrecss">' in text:
        return text
    if any(text.count(a) != 1 for a, _ in GENRE_EDIT) or text.count("function isIzakaya(s)") != 1 or text.count("</head>") != 1:
        print("ジャンルの欄を入れられませんでした（ページの作りが変わっています）")
        return text
    for a, b in GENRE_EDIT:
        text = text.replace(a, b)
    return text.replace("</head>", GENRE_CSS + "</head>")


# 過ぎた日は出さず、今日から先だけにする（こぎの希望）。並び順も残りの日で決める。1/6以降は全部の日をそのまま出す
PAST_EDIT = [
    ("var SHOP_LAST=[];", """function nowKey(){var t=new Date(Date.now()+9*36e5);return t.getUTCFullYear()*10000+(t.getUTCMonth()+1)*100+t.getUTCDate()}
var DAY_KEYS=[20261229,20261230,20261231,20270101,20270102,20270103,20270104,20270105];
var OPENED=nowKey(),PAST=DAY_KEYS.filter(function(k){return k<OPENED}).length;if(PAST>7)PAST=0;
document.documentElement.style.setProperty('--dn',8-PAST);
/* 前の日に開いたままのページは、次に見たときに読み込み直す（コメントを書きかけのときはしない） */
document.addEventListener('visibilitychange',function(){if(!document.hidden&&nowKey()!==OPENED&&![].some.call(document.querySelectorAll('.koe input'),function(i){return i.value}))location.reload()});
var SHOP_LAST=[];"""),
    ("for(var d in t)if(t[d]==='夜のみ')e++;", "for(var d in t)if(+d>=PAST&&t[d]==='夜のみ')e++;"),
    ("s[3].split('').forEach(function(c){if(c==='o'){o++;h++}", "s[3].slice(PAST).split('').forEach(function(c){if(c==='o'){o++;h++}"),
    (" calTiles.forEach(function(t,i){t.setAttribute('aria-pressed',i===selDate);", " calTiles.forEach(function(t,i){if(i<PAST)t.style.display='none';t.setAttribute('aria-pressed',i===selDate);"),
    ("aria-label=\"12月29日から1月5日までの営業カレンダー\">'+DATES.map(function(d,i){var c=", "aria-label=\"'+DATES[PAST][0]+'から1/5までの営業カレンダー\">'+DATES.map(function(d,i){if(i<PAST)return '';var c="),
    ("document.getElementById('q').addEventListener('input',render);", """/* 1/6になったら、募集の帯の代わりにお礼を出す（こぎの希望） */
if(OPENED>20270105)(function(){var b=document.querySelector('.boshu'),d=document.createElement('div');d.className='owari';d.innerHTML='<b>終了しました</b><span>見ていただいた方、情報をいただいた方、ありがとうございました。</span>';if(b){b.parentNode.insertBefore(d,b);b.style.display='none'}else{var m=document.querySelector('main .wrap')||document.querySelector('main');m.insertBefore(d,m.firstChild)}})();
""" + "[].forEach.call(document.querySelectorAll('.stat b'),function(b){if(b.textContent.trim()==='12/29〜1/5')b.textContent=PAST===7?'1/5':DATES[PAST][0]+'〜1/5'});\ndocument.getElementById('q').addEventListener('input',render);"),
]
PAST_CSS = """<style id="pastcss">.owari{background:#232a50;color:#fff;border-radius:18px;padding:20px;margin-bottom:18px;text-align:center;line-height:1.7}.owari b{display:block;font-family:"Zen Maru Gothic",sans-serif;font-weight:900;font-size:22px}.owari span{font-size:15px;font-weight:500}@media(max-width:560px){.owari{padding:14px 12px;margin-bottom:10px;border-radius:12px}.owari b{font-size:19px}.owari span{font-size:14px}}#grid .mini{grid-template-columns:repeat(var(--dn,8),minmax(0,84px))}@media(min-width:561px){.cal{grid-template-columns:repeat(var(--dn,8),minmax(0,1fr))}}</style>
"""


def hide_past(text):
    if '<style id="pastcss">' in text:
        return text
    if any(text.count(a) != 1 for a, _ in PAST_EDIT) or text.count("</head>") != 1:
        print("過ぎた日を消す仕組みを入れられませんでした（ページの作りが変わっています）")
        return text
    for a, b in PAST_EDIT:
        text = text.replace(a, b)
    return text.replace("</head>", PAST_CSS + "</head>")


# 「検索」（お店の一覧まで画面を動かす）と「検索条件をすべてリセット」のボタン（こぎの希望）
FIND_EDIT = [
    ('<select id="genre"></select></div></div>\n',
     '<select id="genre"></select></div></div>\n'
     '<div class="findbtn"><button type="button" id="goBtn">検索</button><button type="button" id="clearBtn">検索条件をすべてリセット</button></div>\n'),
    ("document.getElementById('q').addEventListener('input',render);", """document.getElementById('q').addEventListener('input',render);
document.getElementById('goBtn').onclick=function(){
 if(document.activeElement)document.activeElement.blur();
 var c=document.querySelector('.controls'),y=document.getElementById('count').getBoundingClientRect().top+window.pageYOffset-c.offsetHeight-12;
 window.scrollTo({top:Math.max(0,y),behavior:matchMedia('(prefers-reduced-motion:reduce)').matches?'auto':'smooth'})};
document.getElementById('clearBtn').onclick=function(){
 document.getElementById('q').value='';selArea=selGenre="すべて";selDate=-1;render();areaEl.value=selArea;genreEl.value=selGenre};"""),
]
FIND_CSS = """<style id="findcss">.findbtn{display:flex;gap:10px}.findbtn button{min-height:46px;border-radius:14px;font-family:inherit;font-size:15px;font-weight:700;cursor:pointer;padding:0 18px;white-space:nowrap}#goBtn{flex:1;max-width:320px;background:var(--red);border:2px solid var(--red);color:#fff}#clearBtn{background:#f3d98b;border:2px solid #f3d98b;color:#4a3500}.findbtn button:focus-visible{outline:3px solid var(--gold);outline-offset:2px}@media(max-width:560px){.findbtn{gap:8px}.findbtn button{min-height:42px;font-size:14px;padding:0 12px}#clearBtn{font-size:13px}}</style>
"""


def find_buttons(text):
    if '<style id="findcss">' in text:
        return text
    if any(text.count(a) != 1 for a, _ in FIND_EDIT) or text.count("</head>") != 1:
        print("検索とリセットのボタンを入れられませんでした（ページの作りが変わっています）")
        return text
    for a, b in FIND_EDIT:
        text = text.replace(a, b)
    return text.replace("</head>", FIND_CSS + "</head>")


def restyle(body):
    """Museのページに見た目の直しを入れる。すでに直っている・作りが変わった所はそのままにする。"""
    text = fix_shops(body.decode("utf-8"))
    for old, new in RESTYLE:
        if new in text:
            continue
        if old not in text:
            print("見た目の直しを入れられない所がありました:", old)
        text = text.replace(old, new, 1)
    return find_buttons(hide_past(genre_select(map_link(name_link(protect(phone(add_koe(add_banner(area_select(add_notes(drop_notice(text)))))))))))).encode("utf-8")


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
            return want, count, None, ""
        try:
            body = get(HTML_URL)
        except Exception as e:
            error = Problem("fetch", "ページのファイルを読めませんでした（%s）" % type(e).__name__)
            continue
        if hashlib.sha256(body).hexdigest() == want:
            return want, count, body, man.get("updated_at")
        error = Problem("hash:" + want, "ページのファイルと管理ファイルの組み合わせが合いません")
    raise error


def check(count, body, state, updated=""):
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        raise Problem("broken", "ページの文字が読めません")
    if not text.rstrip().lower().endswith("</html>"):
        raise Problem("broken", "ページが途中で切れています")
    text, bad = drop_bad(fix_marks(text))
    count -= len(bad)       # 管理ファイルの件数には、読めないお店も入っている
    shops, shown = read_counts(text)
    if shops is None or shown is None:
        raise Problem("format", "ページの作りが変わっていて件数を数えられません")
    if shops == count:      # お店データと管理ファイルが合っていれば、画面の表示はこちらでそろえる
        text = set_shown(text, count, updated)
        shops, shown = read_counts(text)
    if not shops == shown == count:
        raise Problem("count:%s:%s:%s" % (count, shops, shown),
                      "件数が合いません（管理ファイル%d・お店データ%d・画面の表示%d）" % (count, shops, shown))
    text, out = only_iwate(text)
    count -= len(out)
    if read_counts(text) != (count, count):
        raise Problem("filter", "県外のお店を外したあとの件数が合いません")
    text, added = add_shops(text)
    count += added
    if read_counts(text) != (count, count):
        raise Problem("add", "お店を足したあとの件数が合いません")
    text, same = drop_same(text)
    count -= same
    if read_counts(text) != (count, count):
        raise Problem("same", "二重のお店を外したあとの件数が合いません")
    if count + len(bad) < state["count"] and os.environ.get("ALLOW_DECREASE") != "true":
        raise Problem("decrease:%d" % count, "件数が減っています（%d件→%d件）。こぎの確認が必要です" % (state["count"], count))
    return text.encode("utf-8"), count, out, bad


def sync():
    if dt.datetime.now(JST).date() > LAST_DAY:
        return output(result="same")
    state = load_state()
    count = "-"
    try:
        sha, count, body, updated = fetch()
        if body is not None and state.get("rejected") == sha and os.environ.get("ALLOW_DECREASE") != "true":
            return output(result="same")   # 公開後の確認で戻した版は、くり返し出さない
        if body is not None:
            body, count, out, bad = check(count, body, state, updated)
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
    body = restyle(body)
    os.makedirs(os.path.dirname(PAGE), exist_ok=True)
    with open(PAGE, "wb") as f:
        f.write(body)
    log("反映", count, ("%s件→%d件" % (state["count"], count) if state["count"] else "初回の公開")
        + ("（県外のため外した：%s）" % "、".join(out) if out else "")
        + ("（書き方が読めず外した：%s）" % "、".join(bad) if bad else ""))
    save_state({"sha256": sha, "page_sha256": hashlib.sha256(body).hexdigest(), "count": count, "problem": ""})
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
            if shops == shown == want["count"] and hashlib.sha256(body).hexdigest() == want.get("page_sha256", want["sha256"]):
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
