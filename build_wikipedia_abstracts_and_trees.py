#!/usr/bin/env python
"""为Wikipedia chunks生成abstracts并建树

1. 读取wikipedia_chunks.txt
2. 每两个chunks生成1个abstract（使用并发API）
3. 保存abstracts并标注来源（从原始txt文件名推断）
4. 为每个来源的abstracts建树
"""

import sys
import os
import re
from pathlib import Path
from dotenv import load_dotenv
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

# 加载环境变量
load_dotenv()

sys.path.insert(0, str(Path(__file__).parent))

from rag_base.build_index import generate_abstracts_batch_concurrent
from rag_base.embed_model import get_embed_model
from trag_tree.build import build_abstract_forest_and_entity_mapping
from lab_1806_vec_db import VecDB as RagVecDB
import tempfile

def parse_chunks_from_file(file_path: str):
    """从wikipedia_chunks.txt解析chunks，识别来源文章
    
    格式:
    BEGIN OF TXT 文章名
    # Chunk 0
    内容...
    # Chunk 1
    内容...
    END OF TXT 文章名
    """
    chunks = []
    current_chunk = []
    current_chunk_id = None
    current_source = None  # 当前文章名
    
    with open(file_path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.rstrip('\n')
            
            # 检查是否是BEGIN OF TXT标记
            begin_match = re.match(r'^BEGIN OF TXT (.+)$', line)
            if begin_match:
                # 保存之前的chunk（如果有）
                if current_chunk_id is not None and current_chunk and current_source:
                    chunks.append({
                        'id': current_chunk_id,
                        'text': '\n'.join(current_chunk).strip(),
                        'source': current_source
                    })
                
                # 开始新文章
                current_source = begin_match.group(1).strip()
                current_chunk_id = None
                current_chunk = []
                continue
            
            # 检查是否是END OF TXT标记
            end_match = re.match(r'^END OF TXT (.+)$', line)
            if end_match:
                # 保存最后一个chunk
                if current_chunk_id is not None and current_chunk and current_source:
                    chunks.append({
                        'id': current_chunk_id,
                        'text': '\n'.join(current_chunk).strip(),
                        'source': current_source
                    })
                
                # 重置状态
                current_source = None
                current_chunk_id = None
                current_chunk = []
                continue
            
            # 检查是否是chunk标题
            chunk_match = re.match(r'^# Chunk (\d+)$', line)
            if chunk_match:
                # 保存之前的chunk
                if current_chunk_id is not None and current_chunk and current_source:
                    chunks.append({
                        'id': current_chunk_id,
                        'text': '\n'.join(current_chunk).strip(),
                        'source': current_source
                    })
                
                # 开始新chunk
                current_chunk_id = int(chunk_match.group(1))
                current_chunk = []
            else:
                # 添加到当前chunk（只有在有source的情况下）
                if current_chunk_id is not None and current_source:
                    current_chunk.append(line)
        
        # 保存最后一个chunk（如果文件没有END OF TXT结尾）
        if current_chunk_id is not None and current_chunk and current_source:
            chunks.append({
                'id': current_chunk_id,
                'text': '\n'.join(current_chunk).strip(),
                'source': current_source
            })
    
    return chunks

def generate_abstracts_for_wikipedia(chunks_file: str, output_dir: str = "./datasets/processed/wikipedia_abstracts"):
    """为Wikipedia chunks生成abstracts
    
    Args:
        chunks_file: wikipedia_chunks.txt文件路径
        output_dir: 输出目录
    """
    print("=" * 80)
    print("步骤1: 解析Wikipedia chunks")
    print("=" * 80)
    
    chunks = parse_chunks_from_file(chunks_file)
    print(f"✓ 解析到 {len(chunks)} 个chunks")
    
    # 检查是否有未标注来源的chunks
    chunks_without_source = [c for c in chunks if not c.get('source')]
    if chunks_without_source:
        print(f"⚠ 警告: {len(chunks_without_source)} 个chunks没有来源标注")
    
    # 按来源分组
    chunks_by_source = {}
    for chunk in chunks:
        source = chunk.get('source')
        if source:
            if source not in chunks_by_source:
                chunks_by_source[source] = []
            chunks_by_source[source].append(chunk)
    
    print(f"✓ 按来源分组: {len(chunks_by_source)} 个文章")
    print(f"  示例文章: {list(chunks_by_source.keys())[:5]}")
    
    # 统计每个文章的chunks数量
    source_counts = {source: len(chunks) for source, chunks in chunks_by_source.items()}
    print(f"  每个文章的chunks数: 最小={min(source_counts.values())}, 最大={max(source_counts.values())}, 平均={sum(source_counts.values())/len(source_counts):.1f}")
    
    print("\n" + "=" * 80)
    print("步骤2: 生成abstracts（每两个chunks生成1个abstract）")
    print("=" * 80)
    
    os.makedirs(output_dir, exist_ok=True)
    
    all_abstracts = []
    model_name = os.getenv("MODEL_NAME") or "ge2.5-pro"
    max_workers = 10  # 并发数
    
    # 增量保存设置：每处理1000个文章保存一次
    save_interval = 1000
    processed_count = 0
    temp_abstracts_file = os.path.join(output_dir, "wikipedia_abstracts_temp.json")
    
    # 为每个来源生成abstracts
    for source, source_chunks in chunks_by_source.items():
        print(f"\n处理来源: {source} ({len(source_chunks)} 个chunks)")
        
        # 每两个chunks配对
        chunk_pairs = []
        pair_metadata = []
        
        for i in range(0, len(source_chunks), 2):
            chunk1 = source_chunks[i]
            chunk2 = source_chunks[i + 1] if i + 1 < len(source_chunks) else None
            
            chunk_pairs.append((
                chunk1['text'],
                chunk2['text'] if chunk2 else None
            ))
            pair_metadata.append({
                'source': source,
                'chunk1_id': chunk1['id'],
                'chunk2_id': chunk2['id'] if chunk2 else None,
                'pair_id': f"{source}_{chunk1['id']}_{chunk2['id'] if chunk2 else 'single'}"
            })
        
        print(f"  生成 {len(chunk_pairs)} 个abstracts（并发模式，max_workers={max_workers}）...")
        
        # 并发生成abstracts
        try:
            abstracts = generate_abstracts_batch_concurrent(chunk_pairs, model_name, max_workers=max_workers)
            
            # 保存abstracts
            for abstract, metadata in zip(abstracts, pair_metadata):
                all_abstracts.append({
                    'abstract': abstract,
                    'source': metadata['source'],
                    'chunk1_id': metadata['chunk1_id'],
                    'chunk2_id': metadata['chunk2_id'],
                    'pair_id': metadata['pair_id']
                })
            
            print(f"  ✓ 完成 {len(abstracts)} 个abstracts")
            
        except Exception as e:
            print(f"  ✗ 生成abstracts失败: {e}")
            import traceback
            traceback.print_exc()
            continue
        
        # 增量保存：每处理save_interval个文章保存一次
        processed_count += 1
        if processed_count % save_interval == 0:
            print(f"\n  保存进度（已处理 {processed_count}/{len(chunks_by_source)} 个文章）...")
            with open(temp_abstracts_file, 'w', encoding='utf-8') as f:
                json.dump(all_abstracts, f, ensure_ascii=False, indent=2)
            print(f"  ✓ 临时文件已保存: {temp_abstracts_file} ({len(all_abstracts)} 个abstracts)")
    
    # 保存所有abstracts（最终保存）
    abstracts_file = os.path.join(output_dir, "wikipedia_abstracts.json")
    with open(abstracts_file, 'w', encoding='utf-8') as f:
        json.dump(all_abstracts, f, ensure_ascii=False, indent=2)
    
    print(f"\n✓ 所有abstracts已保存到: {abstracts_file}")
    print(f"  总abstracts数: {len(all_abstracts)}")
    
    # 按来源统计
    abstracts_by_source = {}
    for abs_item in all_abstracts:
        source = abs_item['source']
        if source not in abstracts_by_source:
            abstracts_by_source[source] = []
        abstracts_by_source[source].append(abs_item)
    
    print(f"\n按来源统计:")
    for source, abs_list in sorted(abstracts_by_source.items(), key=lambda x: len(x[1]), reverse=True)[:10]:
        print(f"  - {source}: {len(abs_list)} 个abstracts")
    
    return all_abstracts, abstracts_by_source

def build_trees_for_wikipedia(abstracts_by_source: dict, output_dir: str = "./datasets/processed/wikipedia_abstracts"):
    """为每个来源的abstracts建树"""
    print("\n" + "=" * 80)
    print("步骤3: 为每个来源的abstracts建树")
    print("=" * 80)
    
    # 读取实体文件（如果有）
    entities_file = "./triviaqa_entities_file.csv"
    entities_list = []
    
    if os.path.exists(entities_file):
        print(f"读取实体文件: {entities_file}")
        import csv
        with open(entities_file, 'r', encoding='utf-8') as f:
            reader = csv.reader(f)
            for row in reader:
                if len(row) >= 2:
                    entities_list.append(row[0].strip())
                    entities_list.append(row[1].strip())
        entities_list = list(set(entities_list))
        print(f"✓ 读取到 {len(entities_list)} 个唯一实体")
    else:
        print(f"⚠ 实体文件不存在: {entities_file}，将使用空实体列表")
    
    # 为每个来源建树
    trees_info = []
    
    for source, abstracts in abstracts_by_source.items():
        print(f"\n处理来源: {source} ({len(abstracts)} 个abstracts)")
        
        # 构建临时向量数据库（仅包含当前来源的abstracts）
        db_dir = os.path.join(tempfile.gettempdir(), f"vec_db_wikipedia_{source}_{os.getpid()}")
        os.makedirs(db_dir, exist_ok=True)
        
        try:
            vec_db = RagVecDB(db_dir)
            table_name = "wikipedia_abstracts"
            
            # 获取embedding模型
            embed_model = get_embed_model()
            
            # 添加abstracts到向量数据库
            print(f"  添加 {len(abstracts)} 个abstracts到向量数据库...")
            for abs_item in abstracts:
                abstract_text = abs_item['abstract']
                metadata = {
                    'type': 'tree_node',
                    'source': source,
                    'source_file': source,  # 用于build_abstract_forest_and_entity_mapping按文件分组
                    'pair_id': abs_item['pair_id'],
                    'chunk1_id': abs_item['chunk1_id'],
                    'chunk2_id': abs_item['chunk2_id']
                }
                
                # 生成embedding
                embedding = embed_model.encode(abstract_text)
                
                # 添加到数据库
                vec_db.insert(table_name, embedding, abstract_text, metadata)
            
            print(f"  ✓ 向量数据库构建完成")
            
            # 建树
            print(f"  调用API分析层级关系建树...")
            abstract_forest, entity_to_abstract_map, entity_abstract_address_map = build_abstract_forest_and_entity_mapping(
                vec_db,
                entities_list,
                table_name=table_name
            )
            
            print(f"  ✓ 建树完成: {len(abstract_forest)} 棵树")
            
            trees_info.append({
                'source': source,
                'tree_count': len(abstract_forest),
                'abstract_count': len(abstracts)
            })
            
            # 清理临时数据库
            import shutil
            shutil.rmtree(db_dir, ignore_errors=True)
            
        except Exception as e:
            print(f"  ✗ 建树失败: {e}")
            import traceback
            traceback.print_exc()
            continue
    
    # 保存建树信息
    trees_info_file = os.path.join(output_dir, "wikipedia_trees_info.json")
    with open(trees_info_file, 'w', encoding='utf-8') as f:
        json.dump(trees_info, f, ensure_ascii=False, indent=2)
    
    print(f"\n✓ 建树信息已保存到: {trees_info_file}")
    print(f"  总来源数: {len(trees_info)}")
    print(f"  总树数: {sum(t['tree_count'] for t in trees_info)}")
    
    return trees_info

def main():
    print("=" * 80)
    print("Wikipedia Chunks: 生成Abstracts并建树")
    print("=" * 80)
    
    # 支持多个可能的路径
    possible_paths = [
        "./datasets/1 2/wikipedia_chunks.txt",
        "./datasets/12/wikipedia_chunks.txt",
        "./datasets/wikipedia_chunks.txt"
    ]
    
    chunks_file = None
    for path in possible_paths:
        if os.path.exists(path):
            chunks_file = path
            break
    
    if not chunks_file:
        print(f"✗ 找不到wikipedia_chunks.txt文件")
        print(f"  尝试过的路径: {possible_paths}")
        return
    
    print(f"✓ 使用文件: {chunks_file}")
    
    output_dir = "./datasets/processed/wikipedia_abstracts"
    
    if not os.path.exists(chunks_file):
        print(f"✗ 文件不存在: {chunks_file}")
        return
    
    start_time = time.time()
    
    # Step 1 & 2: 生成abstracts
    all_abstracts, abstracts_by_source = generate_abstracts_for_wikipedia(chunks_file, output_dir)
    
    # Step 3: 建树
    trees_info = build_trees_for_wikipedia(abstracts_by_source, output_dir)
    
    end_time = time.time()
    elapsed = end_time - start_time
    
    print("\n" + "=" * 80)
    print("✓ 全部完成！")
    print("=" * 80)
    print(f"总耗时: {elapsed:.2f}秒 ({elapsed/60:.1f}分钟)")
    print(f"\n生成的文件:")
    print(f"  1. Abstracts: {output_dir}/wikipedia_abstracts.json")
    print(f"  2. 建树信息: {output_dir}/wikipedia_trees_info.json")

if __name__ == "__main__":
    main()

