#!/bin/sh
# 停止 start_demo.sh 啟動的 IPE 與模擬器
. "$(dirname "$0")/env.sh"
for name in ipe sim; do
  if [ -f "logs/$name.pid" ]; then
    kill "$(cat logs/$name.pid)" 2>/dev/null && echo "已停止 $name"
    rm -f "logs/$name.pid"
  fi
done
