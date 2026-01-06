#!/bin/bash
# 串行运行depth=2和depth=3的benchmark测试

cd /Users/zongyikun/Downloads/CFT-RAG-2025-main

echo "=========================================="
echo "Step 1: 运行 Depth=2 benchmark"
echo "=========================================="

python benchmark/run_benchmark.py \
    --dataset datasets/processed/dart.json \
    --vec-db-key dart \
    --entities-file-name dart_entities_file \
    --search-method 7 \
    --max-hierarchy-depth 2 \
    --max-samples 100 \
    --output benchmark/results/dart_cuckoo_depth2_100.json 2>&1 | tee benchmark/results/dart_cuckoo_depth2_100_new.log

DEPTH2_EXIT_CODE=$?

if [ $DEPTH2_EXIT_CODE -eq 0 ]; then
    echo ""
    echo "=========================================="
    echo "✓ Depth=2 benchmark 完成"
    echo "=========================================="
    echo ""
    echo "Step 2: 运行 Depth=3 benchmark"
    echo "=========================================="
    
    python benchmark/run_benchmark.py \
        --dataset datasets/processed/dart.json \
        --vec-db-key dart \
        --entities-file-name dart_entities_file \
        --search-method 7 \
        --max-hierarchy-depth 3 \
        --max-samples 100 \
        --output benchmark/results/dart_cuckoo_depth3_100.json 2>&1 | tee benchmark/results/dart_cuckoo_depth3_100_new.log
    
    DEPTH3_EXIT_CODE=$?
    
    if [ $DEPTH3_EXIT_CODE -eq 0 ]; then
        echo ""
        echo "=========================================="
        echo "✓ Depth=3 benchmark 完成"
        echo "=========================================="
        echo ""
        echo "所有测试完成！"
    else
        echo ""
        echo "✗ Depth=3 benchmark 失败，退出码: $DEPTH3_EXIT_CODE"
        exit $DEPTH3_EXIT_CODE
    fi
else
    echo ""
    echo "✗ Depth=2 benchmark 失败，退出码: $DEPTH2_EXIT_CODE"
    exit $DEPTH2_EXIT_CODE
fi


