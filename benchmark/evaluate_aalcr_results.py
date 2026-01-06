#!/usr/bin/env python
"""评估AA-LCR benchmark结果：计算ROUGE, BLEU, BERTScore等指标"""

import sys
import json
import os
from pathlib import Path
from typing import List, Dict

sys.path.insert(0, str(Path(__file__).parent.parent))

from benchmark.evaluate_comprehensive import (
    evaluate_with_rouge, evaluate_with_bleu, evaluate_with_bertscore,
    ROUGE_AVAILABLE, BLEU_AVAILABLE, BERTSCORE_AVAILABLE
)


def evaluate_aalcr_results(results_file: str, output_file: str = None):
    """评估AA-LCR benchmark结果
    
    Args:
        results_file: benchmark结果文件路径
        output_file: 评估结果输出文件路径（可选）
    """
    print("=" * 80)
    print("评估AA-LCR Benchmark结果")
    print("=" * 80)
    print(f"结果文件: {results_file}")
    print()
    
    # 加载结果
    with open(results_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    config = data.get('config', {})
    results = data.get('results', [])
    
    print(f"配置:")
    print(f"  - search_method: {config.get('search_method')}")
    print(f"  - max_hierarchy_depth: {config.get('max_hierarchy_depth')}")
    print(f"  - 总样本数: {config.get('total_samples')}")
    print(f"  - 总时间: {config.get('total_time', 0):.2f}秒")
    print()
    
    # 初始化评估器
    rouge_scorer = None
    if ROUGE_AVAILABLE:
        from rouge_score import rouge_scorer
        rouge_scorer = rouge_scorer.RougeScorer(['rouge1', 'rouge2', 'rougeL'], use_stemmer=True)
    
    # 收集所有预测和参考
    predictions = []
    references = []
    total_times = []
    retrieval_times = []
    generation_times = []
    
    for result in results:
        if 'error' in result:
            continue
        
        predictions.append(result.get('prediction', ''))
        references.append(result.get('reference_answer', ''))
        total_times.append(result.get('total_time', 0))
        retrieval_times.append(result.get('retrieval_time', 0))
        generation_times.append(result.get('generation_time', 0))
    
    print(f"有效样本数: {len(predictions)}/{len(results)}")
    print()
    
    # 计算指标
    metrics = {}
    
    # ROUGE指标
    if ROUGE_AVAILABLE and rouge_scorer:
        print("计算ROUGE指标...")
        rouge1_scores = []
        rouge2_scores = []
        rougeL_scores = []
        
        for pred, ref in zip(predictions, references):
            scores = rouge_scorer.score(ref, pred)
            rouge1_scores.append(scores['rouge1'].fmeasure)
            rouge2_scores.append(scores['rouge2'].fmeasure)
            rougeL_scores.append(scores['rougeL'].fmeasure)
        
        metrics['rouge1'] = sum(rouge1_scores) / len(rouge1_scores) if rouge1_scores else 0
        metrics['rouge2'] = sum(rouge2_scores) / len(rouge2_scores) if rouge2_scores else 0
        metrics['rougeL'] = sum(rougeL_scores) / len(rougeL_scores) if rougeL_scores else 0
        print(f"  ✓ ROUGE-1: {metrics['rouge1']:.4f}")
        print(f"  ✓ ROUGE-2: {metrics['rouge2']:.4f}")
        print(f"  ✓ ROUGE-L: {metrics['rougeL']:.4f}")
    else:
        print("⚠ ROUGE不可用")
    
    # BLEU指标
    if BLEU_AVAILABLE:
        print("计算BLEU指标...")
        bleu_scores = []
        for pred, ref in zip(predictions, references):
            bleu = evaluate_with_bleu(pred, ref)
            if bleu is not None:
                bleu_scores.append(bleu)
        
        metrics['bleu'] = sum(bleu_scores) / len(bleu_scores) if bleu_scores else 0
        print(f"  ✓ BLEU: {metrics['bleu']:.4f}")
    else:
        print("⚠ BLEU不可用")
    
    # BERTScore指标
    if BERTSCORE_AVAILABLE:
        print("计算BERTScore指标...")
        try:
            bertscore_result = evaluate_with_bertscore(predictions, references)
            if bertscore_result:
                metrics['bertscore'] = bertscore_result['f1']
                print(f"  ✓ BERTScore: {metrics['bertscore']:.4f}")
        except Exception as e:
            print(f"  ✗ BERTScore计算失败: {e}")
    else:
        print("⚠ BERTScore不可用")
    
    # 时间统计
    print()
    print("时间统计:")
    avg_total_time = sum(total_times) / len(total_times) if total_times else 0
    avg_retrieval_time = sum(retrieval_times) / len(retrieval_times) if retrieval_times else 0
    avg_generation_time = sum(generation_times) / len(generation_times) if generation_times else 0
    
    metrics['avg_total_time'] = avg_total_time
    metrics['avg_retrieval_time'] = avg_retrieval_time
    metrics['avg_generation_time'] = avg_generation_time
    
    print(f"  - 平均总时间: {avg_total_time:.4f}秒")
    print(f"  - 平均检索时间: {avg_retrieval_time:.6f}秒")
    print(f"  - 平均生成时间: {avg_generation_time:.4f}秒")
    
    # 保存评估结果
    evaluation_result = {
        "config": config,
        "metrics": metrics,
        "sample_count": len(predictions)
    }
    
    if output_file:
        os.makedirs(os.path.dirname(output_file) if os.path.dirname(output_file) else '.', exist_ok=True)
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(evaluation_result, f, ensure_ascii=False, indent=2)
        print()
        print(f"✓ 评估结果已保存到: {output_file}")
    
    # 打印总结
    print()
    print("=" * 80)
    print("评估总结")
    print("=" * 80)
    print(f"样本数: {len(predictions)}")
    print(f"ROUGE-1: {metrics.get('rouge1', 0):.4f}")
    print(f"ROUGE-2: {metrics.get('rouge2', 0):.4f}")
    print(f"ROUGE-L: {metrics.get('rougeL', 0):.4f}")
    print(f"BLEU: {metrics.get('bleu', 0):.4f}")
    print(f"BERTScore: {metrics.get('bertscore', 0):.4f}")
    print(f"平均总时间: {avg_total_time:.4f}秒/样本")
    print(f"平均检索时间: {avg_retrieval_time:.6f}秒/样本")
    print(f"平均生成时间: {avg_generation_time:.4f}秒/样本")
    print()
    
    return evaluation_result


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="评估AA-LCR benchmark结果")
    parser.add_argument('--results-file', type=str, required=True,
                       help='benchmark结果文件路径')
    parser.add_argument('--output', type=str, default=None,
                       help='评估结果输出文件路径（可选）')
    
    args = parser.parse_args()
    
    evaluate_aalcr_results(args.results_file, args.output)


if __name__ == "__main__":
    main()


