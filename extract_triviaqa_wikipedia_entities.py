#!/usr/bin/env python
"""
从 TriviaQA Wikipedia 文章中使用 spaCy 提取实体并保存
"""

import os
import sys
import spacy
from pathlib import Path
from typing import Set, List
import csv
try:
    from tqdm import tqdm
    HAS_TQDM = True
except ImportError:
    HAS_TQDM = False

def extract_entities_with_spacy(text: str, nlp) -> Set[str]:
    """
    使用spacy NER提取实体（与查询时的方法一致）
    """
    entities = set()
    
    # 如果文本太长，分批处理（spacy有长度限制）
    max_length = 1000000  # spacy的默认限制
    if len(text) > max_length:
        # 分段处理
        chunks = [text[i:i+max_length] for i in range(0, len(text), max_length)]
        for chunk in chunks:
            doc = nlp(chunk)
            for ent in doc.ents:
                # 保留常见的实体类型
                if ent.label_ in [
                    "PERSON", "ORG", "GPE", "LOC", "EVENT", "WORK_OF_ART",
                    "LAW", "LANGUAGE", "PRODUCT", "MONEY", "DATE", "TIME", "PERCENT",
                    "PER", "MISC", "NORP", "FAC", "CARDINAL", "ORDINAL", "QUANTITY"
                ]:
                    entity_text = ent.text.strip()
                    if len(entity_text) > 1:  # 至少2个字符
                        entities.add(entity_text)
    else:
        doc = nlp(text)
        for ent in doc.ents:
            # 保留常见的实体类型
            if ent.label_ in [
                "PERSON", "ORG", "GPE", "LOC", "EVENT", "WORK_OF_ART",
                "LAW", "LANGUAGE", "PRODUCT", "MONEY", "DATE", "TIME", "PERCENT",
                "PER", "MISC", "NORP", "FAC", "CARDINAL", "ORDINAL", "QUANTITY"
            ]:
                entity_text = ent.text.strip()
                if len(entity_text) > 1:  # 至少2个字符
                    entities.add(entity_text)
    
    return entities


def extract_entities_from_directory(
    directory: str,
    output_file: str,
    max_files: int = None,
    batch_size: int = 100
):
    """
    从目录中的所有 .txt 文件提取实体并保存
    
    Args:
        directory: 包含 .txt 文件的目录路径
        output_file: 输出文件路径（CSV格式）
        max_files: 最大处理文件数（None表示处理全部）
        batch_size: 批处理大小（每处理多少个文件显示进度）
    """
    print(f"正在从目录提取实体: {directory}")
    print(f"输出文件: {output_file}")
    
    # 加载spacy模型
    try:
        print("加载spacy模型 (en_core_web_sm)...")
        nlp = spacy.load("en_core_web_sm")
        print("✓ spaCy模型加载成功")
    except OSError:
        print("错误: 未找到 en_core_web_sm 模型")
        print("请运行: python -m spacy download en_core_web_sm")
        return
    
    # 获取所有 .txt 文件
    txt_files = []
    for root, dirs, files in os.walk(directory):
        for file in files:
            if file.endswith('.txt'):
                txt_files.append(os.path.join(root, file))
    
    if not txt_files:
        print(f"✗ 未找到 .txt 文件在目录: {directory}")
        return
    
    if max_files:
        txt_files = txt_files[:max_files]
        print(f"将处理前 {max_files} 个文件")
    
    print(f"找到 {len(txt_files)} 个 .txt 文件")
    
    # 提取实体
    all_entities = set()
    file_entity_count = {}  # 记录每个文件的实体数
    
    print("\n开始提取实体...")
    if HAS_TQDM:
        file_iterator = tqdm(txt_files, desc="处理文件")
    else:
        file_iterator = txt_files
    for i, file_path in enumerate(file_iterator):
        try:
            # 读取文件
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                text = f.read()
            
            if not text.strip():
                continue
            
            # 提取实体
            entities = extract_entities_with_spacy(text, nlp)
            all_entities.update(entities)
            
            # 记录每个文件的实体数
            filename = os.path.basename(file_path)
            file_entity_count[filename] = len(entities)
            
            # 每处理 batch_size 个文件显示一次统计
            if (i + 1) % batch_size == 0:
                print(f"  已处理 {i + 1}/{len(txt_files)} 个文件，提取到 {len(all_entities)} 个唯一实体")
        
        except Exception as e:
            print(f"\n警告: 处理文件 {file_path} 时出错: {e}")
            continue
    
    print(f"\n✓ 提取完成！")
    print(f"  处理文件数: {len(txt_files)}")
    print(f"  提取的唯一实体数: {len(all_entities)}")
    print(f"  平均每个文件的实体数: {len(all_entities) / len(txt_files):.1f}")
    
    # 保存实体到文件
    print(f"\n保存实体到文件: {output_file}")
    
    # 创建输出目录
    os.makedirs(os.path.dirname(output_file) or '.', exist_ok=True)
    
    # 保存为CSV格式（实体列表，每行一个实体）
    # 如果用户需要实体关系，可以后续处理
    entities_list = sorted(all_entities)
    
    # 保存为简单的实体列表文件（每行一个实体）
    entities_list_file = output_file.replace('.csv', '_list.txt')
    with open(entities_list_file, 'w', encoding='utf-8') as f:
        for entity in entities_list:
            f.write(f"{entity}\n")
    print(f"✓ 实体列表已保存到: {entities_list_file} (共 {len(entities_list)} 个实体)")
    
    # 如果需要，也可以保存为CSV格式（适合后续建立实体关系）
    # CSV格式：可以保存为两列（实体1, 实体2）用于关系，或者单列（实体）
    # 这里我们保存为单列的CSV
    with open(output_file, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['entity'])  # 表头
        for entity in entities_list:
            writer.writerow([entity])
    print(f"✓ 实体CSV文件已保存到: {output_file}")
    
    # 保存统计信息
    stats_file = output_file.replace('.csv', '_stats.txt')
    with open(stats_file, 'w', encoding='utf-8') as f:
        f.write(f"实体提取统计信息\n")
        f.write(f"=" * 50 + "\n")
        f.write(f"处理文件数: {len(txt_files)}\n")
        f.write(f"提取的唯一实体数: {len(all_entities)}\n")
        f.write(f"平均每个文件的实体数: {len(all_entities) / len(txt_files):.1f}\n")
        f.write(f"\n文件实体数统计（前20个文件）:\n")
        sorted_files = sorted(file_entity_count.items(), key=lambda x: x[1], reverse=True)[:20]
        for filename, count in sorted_files:
            f.write(f"  {filename}: {count} 个实体\n")
    print(f"✓ 统计信息已保存到: {stats_file}")
    
    print("\n" + "=" * 50)
    print("✓ 实体提取完成！")
    print("=" * 50)


def main():
    import argparse
    
    parser = argparse.ArgumentParser(
        description="从 TriviaQA Wikipedia 文章中使用 spaCy 提取实体并保存",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 提取所有文件的实体
  python extract_triviaqa_wikipedia_entities.py --input-dir ./datasets/triviaqa-rc/evidence/wikipedia --output ./triviaqa_wikipedia_entities.csv
  
  # 只处理前1000个文件（测试用）
  python extract_triviaqa_wikipedia_entities.py --input-dir ./datasets/triviaqa-rc/evidence/wikipedia --output ./triviaqa_wikipedia_entities.csv --max-files 1000
        """
    )
    
    parser.add_argument('--input-dir', type=str, required=True,
                       help='包含 .txt 文件的目录路径')
    parser.add_argument('--output', type=str, default='./triviaqa_wikipedia_entities.csv',
                       help='输出CSV文件路径（默认: ./triviaqa_wikipedia_entities.csv）')
    parser.add_argument('--max-files', type=int, default=None,
                       help='最大处理文件数（默认: None处理全部）')
    parser.add_argument('--batch-size', type=int, default=100,
                       help='批处理大小（默认: 100）')
    
    args = parser.parse_args()
    
    if not os.path.isdir(args.input_dir):
        print(f"错误: 输入目录不存在: {args.input_dir}")
        return
    
    extract_entities_from_directory(
        directory=args.input_dir,
        output_file=args.output,
        max_files=args.max_files,
        batch_size=args.batch_size
    )


if __name__ == "__main__":
    main()

