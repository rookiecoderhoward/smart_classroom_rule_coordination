#!/bin/sh
# 背景啟動 IPE 與模擬器，再建立資源樹。請先啟動 IN-CSE、MN-CSE、Node-RED。
. "$(dirname "$0")/env.sh"
sh scripts/stop_demo.sh >/dev/null 2>&1
nohup $PY -u ipe/semantic_ipe.py > logs/ipe.log 2>&1 < /dev/null &
echo $! > logs/ipe.pid
nohup $PY -u sim/device_simulator.py > logs/sim.log 2>&1 < /dev/null &
echo $! > logs/sim.pid
sleep 2
$PY setup/setup_cse.py || { echo "資源建立有問題，請執行: $PY scripts/check.py"; exit 1; }
echo ""
echo "IPE 與模擬器已在背景執行。看即時日誌：tail -f logs/ipe.log logs/sim.log"
