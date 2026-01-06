#!/bin/bash
cd /Users/zongyikun/Downloads/CFT-RAG-2025-main
source /Users/zongyikun/opt/anaconda3/bin/activate python310_arm
export ARK_API_KEY="fb37da60-b6f8-4f33-a955-7b0e96c4af64"
export MODEL_NAME="ep-20260102150801-7xrth"
export BASE_URL="https://sr-endpoint.horay.ai"
export OPENAI_API_KEY="sk-busnzngzysfxwzlvyglfezgondkopwjmgqadfvtatrjeauvw"

echo "等待 depth=1 完成..."
while ps aux | grep -q "run_aalcr_benchmark.py.*depth1"; do sleep 30; done
echo "depth=1 已完成，开始运行 depth=2..."

python benchmark/run_aalcr_benchmark.py --max-hierarchy-depth 2 --max-samples 100 --search-method 7 --output ./benchmark/results/aalcr_depth2_100.json --model-name ge2.5-pro 2>&1 | tee benchmark/results/aalcr_depth2_100.log

echo "depth=2 已完成，开始运行 depth=3..."
python benchmark/run_aalcr_benchmark.py --max-hierarchy-depth 3 --max-samples 100 --search-method 7 --output ./benchmark/results/aalcr_depth3_100.json --model-name ge2.5-pro 2>&1 | tee benchmark/results/aalcr_depth3_100.log

echo "depth=3 已完成，开始运行 baseline (search_method=0)..."
python benchmark/run_aalcr_benchmark.py --max-hierarchy-depth 1 --max-samples 100 --search-method 0 --output ./benchmark/results/aalcr_baseline_100.json --model-name ge2.5-pro 2>&1 | tee benchmark/results/aalcr_baseline_100.log

echo "所有benchmark测试完成！"
