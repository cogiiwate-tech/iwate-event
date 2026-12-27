#!/bin/bash
# nenmatsu_tsuika.json に足したお店を公開ページへ反映し、公開後の件数まで確かめる
set -e
cd "$(dirname "$0")/.."
python3 - <<'P'
import json, re
rows = [i["row"] for i in json.load(open("tools/nenmatsu_tsuika.json", encoding="utf-8"))]
for r in rows:
    assert len(r) >= 7 and all(isinstance(x, str) for x in r) and re.fullmatch(r"[oxs?]{8}", r[3]), "書き方がおかしいお店: %s" % r[0]
assert len({r[0] for r in rows}) == len(rows), "同じ店名が2回あります"
p = "tools/nenmatsu_state.json"
s = json.load(open(p, encoding="utf-8"))
s["sha256"] = ""      # 空にすると、次の自動反映で必ず作り直す
json.dump(s, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
P
git add tools/nenmatsu_tsuika.json tools/nenmatsu_form.json tools/nenmatsu_state.json
git commit -q -m "nenmatsu: フォームに届いたお店を反映"
git pull -q --rebase origin main
git push -q origin HEAD:main
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
R=repos/cogiiwate-tech/iwate-event/actions
gh api -X POST $R/workflows/nenmatsu.yml/dispatches -f ref=main
for i in $(seq 24); do
  sleep 20
  s=$(gh api "$R/workflows/nenmatsu.yml/runs?event=workflow_dispatch&created=>=$since&per_page=1" -q '.workflow_runs[0]|"\(.status) \(.conclusion)"')
  case "$s" in completed*) break;; esac
done
git pull -q --rebase origin main
echo "結果: $s"; tail -n 1 tools/nenmatsu_log.md
[ "$s" = "completed success" ]
