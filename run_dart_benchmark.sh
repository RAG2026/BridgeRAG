#!/bin/bash
# DART Benchmark运行脚本

DATASET="datasets/processed/dart.json"
VEC_DB_KEY="dart"
ENTITIES_FILE="dart_entities_file"
MAX_SAMPLES=100  # 可以调整

echo "=========================================="
echo "开始运行DART Benchmark"
echo "=========================================="
echo

# 1. Baseline (search_method=0)
echo "1. 运行Baseline (search_method=0)..."
python benchmark/run_benchmark.py \
    --dataset "$DATASET" \
    --vec-db-key "$VEC_DB_KEY" \
    --entities-file-name "$ENTITIES_FILE" \
    --search-method 0 \
    --max-samples $MAX_SAMPLES \
    --output "benchmark/results/dart_baseline_${MAX_SAMPLES}.json"

echo
echo "=========================================="
echo

# 2. Cuckoo Filter depth=1
echo "2. 运行Cuckoo Filter depth=1 (search_method=7, max_hierarchy_depth=1)..."
python benchmark/run_benchmark.py \
    --dataset "$DATASET" \
    --vec-db-key "$VEC_DB_KEY" \
    --entities-file-name "$ENTITIES_FILE" \
    --search-method 7 \
    --max-hierarchy-depth 1 \
    --max-samples $MAX_SAMPLES \
    --output "benchmark/results/dart_cuckoo_depth1_${MAX_SAMPLES}.json"

echo
echo "=========================================="
echo

# 3. Cuckoo Filter depth=2
echo "3. 运行Cuckoo Filter depth=2 (search_method=7, max_hierarchy_depth=2)..."
python benchmark/run_benchmark.py \
    --dataset "$DATASET" \
    --vec-db-key "$VEC_DB_KEY" \
    --entities-file-name "$ENTITIES_FILE" \
    --search-method 7 \
    --max-hierarchy-depth 2 \
    --max-samples $MAX_SAMPLES \
    --output "benchmark/results/dart_cuckoo_depth2_${MAX_SAMPLES}.json"

echo
echo "=========================================="
echo

# 4. Cuckoo Filter depth=3
echo "4. 运行Cuckoo Filter depth=3 (search_method=7, max_hierarchy_depth=3)..."
python benchmark/run_benchmark.py \
    --dataset "$DATASET" \
    --vec-db-key "$VEC_DB_KEY" \
    --entities-file-name "$ENTITIES_FILE" \
    --search-method 7 \
    --max-hierarchy-depth 3 \
    --max-samples $MAX_SAMPLES \
    --output "benchmark/results/dart_cuckoo_depth3_${MAX_SAMPLES}.json"

echo
echo "=========================================="
echo "所有Benchmark运行完成！"
echo "=========================================="
