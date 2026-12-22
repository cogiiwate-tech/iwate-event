#!/bin/bash
# 年末年始ページと記録だけを保存する（ほかの更新と重なったら取り込んでからやり直す）
set -e
git add -A nenmatsu tools/nenmatsu_state.json tools/nenmatsu_log.md 2>/dev/null || git add -A tools
git commit -q -m "$1"
for i in 1 2 3 4; do
  git push -q origin HEAD:main && exit 0
  sleep $((i * 5))
  git pull -q --rebase origin main
done
exit 1
