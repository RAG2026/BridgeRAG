#!/usr/bin/env python
"""简化版评估脚本：快速计算ROUGE、BLEU等指标"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# 尝试导入评估库
try:
    from rouge_score import rouge_scorer
    ROUGE_AVAILABLE = True
except ImportError:
    ROUGE_AVAILABLE = False
    print("Warning: rouge_score not available")

try:
    from nltk.translate.bleu_score import sentence_bleu, SmoothingFunction
    from nltk.tokenize import word_tokenize
    import nltk
    try:
        nltk.data.find('tokenizers/punkt')
    except LookupError:
        try:
            nltk.download('punkt', quiet=True)
        except:
            pass
    BLEU_AVAILABLE = True
except ImportError:
    BLEU_AVAILABLE = False
    print("Warning: nltk not available")

def evaluate_simple(results_file: str):
    """简化评估"""
    print("=" * 80)
    print("AA-LCR Benchmark 评估结果 (depth=1)")
    print("=" * 80)
    
    # 加载结果
    with open(results_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    config = data.get('config', {})
    results = data.get('results', [])
    
    print(f"\n配置:")
    print(f"  - search_method: {config.get('search_method')} (Cuckoo Filter)")
    print(f"  - max_hierarchy_depth: {config.get('max_hierarchy_depth')}")
    print(f"  - model_name: {config.get('model_name')}")
    print(f"  - 总样本数: {config.get('total_samples')}")
    
    # 收集数据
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
    
    print(f"\n有效样本数: {len(predictions)}/{len(results)}")
    
    # 时间统计
    print(f"\n时间统计:")
    avg_total = sum(total_times) / len(total_times) if total_times else 0
    avg_retrieval = sum(retrieval_times) / len(retrieval_times) if retrieval_times else 0
    avg_generation = sum(generation_times) / len(generation_times) if generation_times else 0
    
    print(f"  - 总时间: {config.get('total_time', 0):.2f}秒")
    print(f"  - 平均总时间: {avg_total:.4f}秒/样本")
    print(f"  - 平均检索时间: {avg_retrieval:.6f}秒/样本")
    print(f"  - 平均生成时间: {avg_generation:.4f}秒/样本")
    
    # ROUGE指标
    metrics = {}
    if ROUGE_AVAILABLE:
        print(f"\n计算ROUGE指标...")
        rouge_scorer_obj = rouge_scorer.RougeScorer(['rouge1', 'rouge2', 'rougeL'], use_stemmer=True)
        rouge1_scores = []
        rouge2_scores = []
        rougeL_scores = []
        
        for pred, ref in zip(predictions, references):
            scores = rouge_scorer_obj.score(ref, pred)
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
        print(f"\n⚠ ROUGE不可用")
    
    # BLEU指标
    if BLEU_AVAILABLE:
        print(f"\n计算BLEU指标...")
        smoothing = SmoothingFunction().method1
        bleu_scores = []
        
        for pred, ref in zip(predictions, references):
            try:
                ref_tokens = word_tokenize(ref.lower())
                pred_tokens = word_tokenize(pred.lower())
                bleu = sentence_bleu([ref_tokens], pred_tokens, smoothing_function=smoothing)
                bleu_scores.append(bleu)
            except:
                pass
        
        metrics['bleu'] = sum(bleu_scores) / len(bleu_scores) if bleu_scores else 0
        print(f"  ✓ BLEU: {metrics['bleu']:.4f}")
    else:
        print(f"\n⚠ BLEU不可用")
    
    # 保存结果
    evaluation_result = {
        "config": config,
        "metrics": metrics,
        "time_stats": {
            "avg_total_time": avg_total,
            "avg_retrieval_time": avg_retrieval,
            "avg_generation_time": avg_generation,
            "total_time": config.get('total_time', 0)
        },
        "sample_count": len(predictions)
    }
    
    output_file = results_file.replace('.json', '_evaluation.json')
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(evaluation_result, f, ensure_ascii=False, indent=2)
    
    print(f"\n" + "=" * 80)
    print("评估总结")
    print("=" * 80)
    print(f"样本数: {len(predictions)}")
    if metrics:
        print(f"ROUGE-1: {metrics.get('rouge1', 0):.4f}")
        print(f"ROUGE-2: {metrics.get('rouge2', 0):.4f}")
        print(f"ROUGE-L: {metrics.get('rougeL', 0):.4f}")
        print(f"BLEU: {metrics.get('bleu', 0):.4f}")
    print(f"平均总时间: {avg_total:.4f}秒/样本")
    print(f"平均检索时间: {avg_retrieval:.6f}秒/样本")
    print(f"平均生成时间: {avg_generation:.4f}秒/样本")
    print(f"\n✓ 评估结果已保存到: {output_file}")
    print("=" * 80)
    
    return evaluation_result

if __name__ == "__main__":
    results_file = sys.argv[1] if len(sys.argv) > 1 else "benchmark/results/aalcr_depth1.json"
    evaluate_simple(results_file)


