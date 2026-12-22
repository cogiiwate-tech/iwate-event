#!/bin/bash
# いつもの「イベント情報の自動更新」を起動して、サイト全体を公開し直す
set -e
sha=$(git rev-parse HEAD)
for try in 1 2; do
  since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  gh workflow run update.yml --ref main
  id=""
  for i in $(seq 12); do
    sleep 5
    id=$(gh run list --workflow update.yml --event workflow_dispatch --created ">=$since" --limit 1 --json databaseId -q '.[0].databaseId')
    [ -n "$id" ] && break
  done
  if [ -n "$id" ] && gh run watch "$id" --exit-status --interval 10 >/dev/null; then
    echo "公開の作業が終わりました（$sha）"; exit 0
  fi
  sleep 45
done
echo "公開の作業に失敗しました"; exit 1
