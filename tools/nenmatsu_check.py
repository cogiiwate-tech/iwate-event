# -*- coding: utf-8 -*-
"""年末年始ページの点検。営業の印（●◐休み？）と説明文の食いちがいなど、間違いかもしれない所を書き出す。
ページは変えない。使い方： python3 tools/nenmatsu_check.py [ページのファイル]
"""
import collections
import hashlib
import json
import os
import re
import sys
import unicodedata

import nenmatsu_sync as n

MARK = {"o": "営業", "s": "短縮・特別", "x": "休み", "?": "未確認"}
REST = r"休業|休館|休園|休み|お休み|定休|店休|閉店(?!時)|休$"
OPEN = r"営業|開店|開館|時間|通常|まで|より|から|のみ|貸切|予約|閉店時刻"


def meaning(rest):
    """説明文の1区切りが 休み(x)／営業(open)／未確認(?) のどれを言っているか。決められないときは空。"""
    t = re.sub(r"（[^）]*）", "", rest)
    if re.search(r"未確認|未掲載|不明", t):
        return "?" if not re.search(n.CLOCK, t) else ""
    half = re.search(r"(夜|昼|午前|午後|ランチ|ディナー|カフェ)(の部)?(は)?(お)?休み|再開|休まず|休みなし|無休|この日で閉店", t)
    if re.search(REST, t) and not half and not re.search(n.CLOCK, t):
        return "x"
    if re.search(n.CLOCK, t) or (re.search(r"営業|開館|開園", t) and not re.search(r"再開|最終", t)):
        return "open"
    return ""


def check(rows):
    out = []
    for r in rows:
        said = collections.defaultdict(set)
        for seg in re.split(r"[／。]", r[4]):
            days, rest = n.leading_days(seg.strip())
            m = meaning(rest) if days else ""
            for i in days:
                if m:
                    said[i].add(m)
        for i in sorted(said):
            c, m = r[3][i], said[i]
            day = "%d/%d" % n.DAYS[i]
            if len(m) > 1:
                continue
            m = next(iter(m))
            if (m == "x" and c != "x") or (m == "open" and c in "x?") or (m == "?" and c != "?"):
                out.append(("印と文", r[0], "%sの印は「%s」、文は「%s」 ｜ %s" % (day, MARK[c], {"x": "休み", "open": "営業", "?": "未確認"}[m], r[4])))
        told = set()
        for seg in re.split(r"[／。、]", r[4]):
            told |= n.leading_days(seg.strip())[0]
        bare = [i for i in range(8) if i not in told and r[3][i] != "?"]
        if bare and (not re.search(r"通常(営業|どおり|通り)|無休|休まず|その他|まで営業|から営業|から開館|年末年始も", r[4])):
            out.append(("文にない日", r[0], "%sの印の根拠が文にない ｜ 印 %s ｜ %s" % ("・".join("%d/%d" % n.DAYS[i] for i in bare), r[3], r[4])))
        if r[1] and r[1] not in n.IWATE:
            out.append(("市町村", r[0], "市町村が「%s」" % r[1]))
        place = re.search(r"(?:岩手県)?(?:[^\s・／]{1,4}郡)?([^\s・／0-9]{1,5}?[市町村])", r[6])
        if place and r[1] and place.group(1) in n.IWATE and place.group(1) != r[1]:
            out.append(("市町村", r[0], "市町村は「%s」、住所は「%s」" % (r[1], r[6][:40])))
        if not r[1]:
            out.append(("市町村", r[0], "市町村が空"))
    key = lambda s: re.sub(r"[\s・（）()「」]", "", unicodedata.normalize("NFKC", s)).lower()
    seen = collections.defaultdict(list)
    for r in rows:
        seen[key(r[0])].append(r[0])
    out += [("重複", v[0], "同じ名前が%d件" % len(v)) for v in seen.values() if len(v) > 1]
    ks = [(key(r[0]), r) for r in rows]
    for a in range(len(ks)):
        for b in range(a + 1, len(ks)):
            x, y = ks[a], ks[b]
            if x[0] != y[0] and x[1][1] == y[1][1] and min(len(x[0]), len(y[0])) >= 3 and (x[0] in y[0] or y[0] in x[0]):
                out.append(("重複かも", x[1][0], "「%s」と同じお店？" % y[1][0]))
    return out


if __name__ == "__main__":
    page = sys.argv[1] if len(sys.argv) > 1 else n.PAGE
    text = open(page, encoding="utf-8").read()
    rows, _ = json.JSONDecoder().raw_decode(text, re.search(r"var SHOPS\s*=\s*", text).end())
    found = check(rows)
    if n.read_counts(text) != (len(rows), len(rows)):
        found.append(("件数", "ページ全体", "表示の件数と実際の件数が違う"))
    m = re.search(r"var NOTE=(\{.*?\});", text)
    want = {str(k): {str(d): w for d, w in v.items()} for k, v in enumerate(map(n.notes, rows)) if v}
    if m and json.loads(m.group(1)) != want:
        found.append(("目印", "ページ全体", "「昼のみ」などの目印がお店とずれている"))
    if "var SHOP_LAST" in text and "SHOP_RAW" not in text:
        found.append(("目印", "ページ全体", "並べ替えで目印が別のお店に付く状態"))
    # 前に見て問題なしと決めた所（nenmatsu_check_ok.json）は、文か印が変わらないかぎり出さない
    path = os.path.join(n.ROOT, "tools", "nenmatsu_check_ok.json")
    ok = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    mark = lambda f: hashlib.sha256("|".join(f).encode()).hexdigest()[:16]
    new = [f for f in found if mark(f) not in ok]
    print("%d件を点検、新しく気になる所 %d（確認ずみ %d）" % (len(rows), len(new), len(found) - len(new)))
    for f in new:
        print("- <%s> [%s] %s：%s" % ((mark(f),) + f))
