#!/usr/bin/env bash
# 一键启动 CNAA 评估栈（vLLM MTP+CUDA Graphs 提速版 + 可选完整评估 run）
#
# 用法:
#   ./start-eval.sh                  仅启动 vLLM（就绪后返回）
#   ./start-eval.sh live-agent-12    vLLM + 完整 assess run + 收尾链(自动出对比主表)
#   ./start-eval.sh stop             停止 vLLM / assess run / 收尾链
#
# 提速配置(实测 ~8x 于原始串行): MTP 投机解码 + FP8 KV cache +
# torch.compile/CUDA Graphs(勿加 --enforce-eager) + max-num-seqs 16
# (hybrid Mamba 模型 cudagraph 要求 <= Mamba cache blocks 数)。
# 客户端并发度在 benchmarks/configs/boutique_live_agent.yaml 的
# llm.max_concurrency 控制。
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
mkdir -p runs

MODEL=/home/xueht/models/Qwen38-27B
PORT=8000
CONFIG=benchmarks/configs/boutique_live_agent.yaml
VLLM_LOG=runs/vllm-serve.log

source /home/xueht/miniconda3/etc/profile.d/conda.sh
conda activate sesora
export NO_PROXY=192.168.5.51,127.0.0.1,localhost
export no_proxy=192.168.5.51,127.0.0.1,localhost
export CNAA_LLM_API_KEY=local

# ---------- stop ----------
if [ "${1:-}" = "stop" ]; then
    # 按真实进程名匹配, 不用 pkill -f (会误杀含该字符串的包装 shell)
    PIDS=$(ps -eo pid,args | awk '/vllm serve \/home\/xueht\/models|VLLM::EngineCore|python cli\.py --config|finalize-.*-chain\.sh/ {print $1}')
    [ -n "$PIDS" ] && kill $PIDS 2>/dev/null
    sleep 8
    LEFT=$(ps -eo pid,args | awk '/VLLM::EngineCore|vllm serve \/home\/xueht\/models/ {print $1}')
    [ -n "$LEFT" ] && kill -9 $LEFT 2>/dev/null
    echo "[stop] done. GPU: $(nvidia-smi --query-gpu=memory.used --format=csv,noheader 2>/dev/null || echo n/a)"
    exit 0
fi

RUN_ID="${1:-}"

# ---------- vLLM ----------
if curl -s -m 3 "http://127.0.0.1:$PORT/v1/models" | grep -q qwen3.8-27b; then
    echo "[vllm] already serving on :$PORT, reuse"
else
    echo "[vllm] starting (MTP + fp8 KV + CUDA Graphs), log: $VLLM_LOG"
    nohup vllm serve "$MODEL" \
        --max-model-len 8192 --max-num-seqs 16 \
        --served-model-name qwen3.8-27b --reasoning-parser qwen3 \
        --gpu-memory-utilization 0.92 --kv-cache-dtype fp8 \
        --speculative-config '{"method":"mtp","num_speculative_tokens":1}' \
        > "$VLLM_LOG" 2>&1 &
    echo "[vllm] wrapper PID=$! (编译+graph捕获需数分钟)"
    READY=0
    for _ in $(seq 1 180); do
        sleep 5
        if curl -s -m 3 "http://127.0.0.1:$PORT/v1/models" | grep -q qwen3.8-27b; then
            READY=1; break
        fi
        if grep -q "Engine core initialization failed\|RuntimeError" "$VLLM_LOG" 2>/dev/null; then
            echo "[vllm] ERROR: startup failed, see $VLLM_LOG"; exit 1
        fi
    done
    if [ "$READY" != 1 ]; then
        echo "[vllm] ERROR: not ready in 900s, see $VLLM_LOG"; exit 1
    fi
    echo "[vllm] ready"
fi

[ -z "$RUN_ID" ] && { echo "[done] vLLM only. 跑评估: ./start-eval.sh <run-id>"; exit 0; }

# ---------- assess run ----------
if [ -e "runs/$RUN_ID/report.json" ]; then
    echo "[run] ERROR: runs/$RUN_ID/report.json 已存在, 换个 run-id"; exit 1
fi
echo "[run] starting assess --run-id $RUN_ID"
nohup python cli.py --config "$CONFIG" assess --run-id "$RUN_ID" \
    > "runs/$RUN_ID-console.log" 2>&1 &
sleep 5
RUN_PID=$(ps -eo pid,comm,args | awk -v rid="$RUN_ID" '$2=="python" && index($0, "assess --run-id " rid) {print $1; exit}')
if [ -z "$RUN_PID" ]; then
    echo "[run] ERROR: assess 进程未起来, see runs/$RUN_ID-console.log"; exit 1
fi
echo "[run] PID=$RUN_PID, console: runs/$RUN_ID-console.log"

# ---------- 收尾链: run 结束 -> 校验报告 -> 三方主表 ----------
CHAIN="runs/finalize-$RUN_ID-chain.sh"
cat > "$CHAIN" <<EOF
#!/usr/bin/env bash
set -u
cd "$ROOT"
source /home/xueht/miniconda3/etc/profile.d/conda.sh
conda activate sesora
export NO_PROXY=192.168.5.51,127.0.0.1,localhost no_proxy=192.168.5.51,127.0.0.1,localhost
echo "[chain] waiting for $RUN_ID (PID $RUN_PID) ..."
while kill -0 $RUN_PID 2>/dev/null; do sleep 60; done
echo "[chain] run exited at \$(date '+%F %T')"
if [ ! -f "runs/$RUN_ID/report.json" ]; then
    echo "[chain] ERROR: report.json missing, see runs/$RUN_ID-console.log"; exit 1
fi
# 把新 run 纳入 compare3 的两处 run 列表(幂等)
python - <<'PYEOF'
import pathlib
p = pathlib.Path('.tmp-sc-adapter/compare3.py')
s = p.read_text()
rid = "$RUN_ID"
if f'"{rid}"' not in s:
    s = s.replace('"live-agent-11"):', f'"live-agent-11", "{rid}"):')
    p.write_text(s)
PYEOF
python .tmp-sc-adapter/compare3.py > ".tmp-sc-adapter/final-compare-$RUN_ID.txt" 2>&1
echo "[chain] final-compare-$RUN_ID.txt written at \$(date '+%F %T')"
EOF
nohup bash "$CHAIN" > "runs/finalize-$RUN_ID-chain.log" 2>&1 &
echo "[chain] PID=$!, 主表将产出: .tmp-sc-adapter/final-compare-$RUN_ID.txt"
echo "[done] 预计 ~2h 完成; 进度: tail -f runs/$RUN_ID-console.log"