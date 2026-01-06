#!/usr/bin/env python
"""下载并处理HotpotQA数据集

HotpotQA数据集结构:
- question: 问题
- answer: 答案
- context: 上下文（包含sentences和title），这是用于构建向量数据库的文本
- supporting_facts: 支持事实
- type: 类型 (bridge/comparison)
- level: 难度级别 (easy/medium/hard)
"""

import json
import os
import sys
from pathlib import Path
from typing import List, Dict, Any

sys.path.insert(0, str(Path(__file__).parent.parent))

try:
    from datasets import load_dataset
    HUGGINGFACE_AVAILABLE = True
except ImportError:
    HUGGINGFACE_AVAILABLE = False
    print("Warning: datasets库未安装，请运行: pip install datasets")


def extract_context_chunks(context: Dict[str, Any]) -> List[str]:
    """从context中提取文本chunks（用于构建向量数据库）
    
    Args:
        context: 包含title和sentences的字典
        
    Returns:
        文本chunks列表，每个chunk是一个段落（包含标题和句子）
    """
    chunks = []
    titles = context.get('title', [])
    sentences_list = context.get('sentences', [])
    
    # sentences_list是一个二维列表: [[sent1, sent2], [sent3], ...]
    # 每个子列表对应一个段落
    for i, sentences in enumerate(sentences_list):
        if not sentences:
            continue
        
        # 获取对应的标题（如果有）
        title = titles[i] if i < len(titles) else ""
        
        # 将段落中的所有句子合并
        paragraph_text = " ".join(sentences)
        
        # 如果有标题，添加到段落开头
        if title:
            chunk_text = f"{title}\n{paragraph_text}"
        else:
            chunk_text = paragraph_text
        
        chunks.append(chunk_text.strip())
    
    return chunks


def load_hotpotqa_dataset(split: str = "validation", subset: str = "distractor") -> List[Dict[str, Any]]:
    """加载HotpotQA数据集
    
    Args:
        split: 数据集划分 ('train', 'validation')
        subset: 子集 ('distractor', 'fullwiki')
        
    Returns:
        包含原始数据和处理后数据的列表
    """
    if not HUGGINGFACE_AVAILABLE:
        print("✗ datasets库未安装")
        return []
    
    try:
        # 使用镜像以加快下载速度（如果设置了环境变量）
        hf_endpoint = os.environ.get('HF_ENDPOINT', '')
        if hf_endpoint:
            print(f"使用镜像: {hf_endpoint}")
        
        print(f"正在从HuggingFace下载HotpotQA数据集 (subset={subset}, split={split})...")
        dataset = load_dataset("hotpot_qa", subset, split=split)
        
        results = []
        all_context_chunks = []  # 收集所有context chunks（用于构建向量数据库）
        
        for item in dataset:
            # 提取QA对
            qa_item = {
                "prompt": item.get('question', ''),
                "answer": item.get('answer', ''),
                "expected_answer": item.get('answer', ''),
                "type": item.get('type', ''),
                "level": item.get('level', ''),
                "id": item.get('id', '')
            }
            
            # 提取context中的文本chunks
            context = item.get('context', {})
            context_chunks = extract_context_chunks(context)
            
            # 将context chunks添加到QA item中（用于后续处理）
            qa_item["context_chunks"] = context_chunks
            
            results.append(qa_item)
            all_context_chunks.extend(context_chunks)
        
        print(f"✓ 成功加载 {len(results)} 条HotpotQA数据")
        print(f"✓ 提取了 {len(all_context_chunks)} 个context chunks")
        print(f"  - 平均每个样本有 {len(all_context_chunks) / len(results) if results else 0:.1f} 个chunks")
        
        return results, all_context_chunks
        
    except Exception as e:
        print(f"✗ 加载HotpotQA数据集失败: {e}")
        import traceback
        traceback.print_exc()
        return [], []


def save_hotpotqa_qa_dataset(data: List[Dict[str, Any]], output_path: str):
    """保存QA数据集（用于评估）"""
    # 移除context_chunks字段，只保留QA相关信息
    qa_data = []
    for item in data:
        qa_item = {
            "prompt": item.get('prompt', ''),
            "answer": item.get('answer', ''),
            "expected_answer": item.get('expected_answer', ''),
            "type": item.get('type', ''),
            "level": item.get('level', ''),
            "id": item.get('id', '')
        }
        qa_data.append(qa_item)
    
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(qa_data, f, ensure_ascii=False, indent=2)
    
    print(f"✓ QA数据集已保存到: {output_path} ({len(qa_data)} 条)")


def save_hotpotqa_context_chunks(chunks: List[str], output_path: str):
    """保存context chunks（用于构建向量数据库）"""
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    
    # 保存为JSON格式（列表）
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(chunks, f, ensure_ascii=False, indent=2)
    
    print(f"✓ Context chunks已保存到: {output_path} ({len(chunks)} 个chunks)")
    
    # 同时保存为文本格式（用于兼容现有的chunk处理逻辑）
    txt_path = output_path.replace('.json', '.txt')
    with open(txt_path, 'w', encoding='utf-8') as f:
        for i, chunk in enumerate(chunks):
            f.write(f"# Chunk {i}\n")
            f.write(chunk)
            f.write("\n\n")
    
    print(f"✓ Context chunks文本文件已保存到: {txt_path}")


def main():
    """主函数"""
    import argparse
    
    parser = argparse.ArgumentParser(description="下载并处理HotpotQA数据集")
    parser.add_argument('--subset', type=str, choices=['distractor', 'fullwiki'], 
                       default='distractor', help='数据集子集')
    parser.add_argument('--split', type=str, choices=['train', 'validation'], 
                       default='validation', help='数据集划分')
    parser.add_argument('--output-dir', type=str, default='./datasets/processed',
                       help='输出目录')
    parser.add_argument('--save-context', action='store_true',
                       help='是否保存context chunks（用于构建向量数据库）')
    
    args = parser.parse_args()
    
    print("=" * 80)
    print("下载并处理HotpotQA数据集")
    print("=" * 80)
    print(f"子集: {args.subset}")
    print(f"划分: {args.split}")
    print(f"输出目录: {args.output_dir}")
    print("=" * 80)
    
    # 加载数据集
    results, context_chunks = load_hotpotqa_dataset(args.split, args.subset)
    
    if not results:
        print("\n✗ 未能加载数据")
        return
    
    os.makedirs(args.output_dir, exist_ok=True)
    
    # 保存QA数据集
    qa_output_path = os.path.join(args.output_dir, f'hotpotqa_{args.subset}_{args.split}.json')
    save_hotpotqa_qa_dataset(results, qa_output_path)
    
    # 保存context chunks（如果指定）
    if args.save_context:
        context_output_path = os.path.join(args.output_dir, f'hotpotqa_{args.subset}_{args.split}_context_chunks.json')
        save_hotpotqa_context_chunks(context_chunks, context_output_path)
    
    # 打印统计信息
    print("\n" + "=" * 80)
    print("数据集统计信息")
    print("=" * 80)
    print(f"QA对数量: {len(results)}")
    print(f"Context chunks数量: {len(context_chunks)}")
    
    # 按类型统计
    type_counts = {}
    level_counts = {}
    for item in results:
        qa_type = item.get('type', 'unknown')
        level = item.get('level', 'unknown')
        type_counts[qa_type] = type_counts.get(qa_type, 0) + 1
        level_counts[level] = level_counts.get(level, 0) + 1
    
    print(f"\n按类型分布:")
    for qa_type, count in type_counts.items():
        print(f"  - {qa_type}: {count}")
    
    print(f"\n按难度分布:")
    for level, count in level_counts.items():
        print(f"  - {level}: {count}")
    
    print("\n" + "=" * 80)
    print("✓ 处理完成！")
    print("=" * 80)
    print(f"\n生成的文件:")
    print(f"  1. QA数据集（用于评估）: {qa_output_path}")
    if args.save_context:
        print(f"  2. Context chunks（用于构建向量数据库）: {context_output_path}")
        print(f"  3. Context chunks文本文件: {context_output_path.replace('.json', '.txt')}")
    print(f"\n数据格式说明:")
    print(f"  - prompt: 问题（用于评估）")
    print(f"  - answer: 答案（用于评估）")
    print(f"  - expected_answer: 期望答案（用于评估）")
    print(f"  - context_chunks: 上下文文本（用于构建向量数据库）")


if __name__ == "__main__":
    main()

