#!/usr/bin/env python
"""
为 AA-LCR 数据集构建 Abstract Trees
- 等待 abstract 生成完成
- 构建向量数据库（包含chunks和abstracts）
- 调用 build_abstract_forest_and_entity_mapping 建树（每棵树最多1000个abstracts）
- 更新 Cuckoo Filter
"""

import os
import sys
import json
import time
from pathlib import Path
from typing import List, Dict

# 设置 API 配置
os.environ['ARK_API_KEY'] = "fb37da60-b6f8-4f33-a955-7b0e96c4af64"

sys.path.insert(0, str(Path(__file__).parent))

from trag_tree import hash
from trag_tree.set_cuckoo_abstract_addresses import update_cuckoo_filter_with_abstract_addresses
from rag_base.build_index import load_vec_db
from rag_base.embed_model import get_embed_model
from tqdm.autonotebook import tqdm


def wait_for_abstracts_completion(
    abstracts_file: str = "./extracted_data/aalcr/aalcr_abstracts.json",
    check_interval: int = 60
):
    """
    等待 abstract 生成完成
    
    Args:
        abstracts_file: abstract 文件路径
        check_interval: 检查间隔（秒）
    """
    print("=" * 80)
    print("等待 abstract 生成完成...")
    print("=" * 80)
    
    while True:
        if os.path.exists(abstracts_file):
            try:
                with open(abstracts_file, 'r', encoding='utf-8') as f:
                    abstracts = json.load(f)
                print(f"✓ Abstract 文件已生成，包含 {len(abstracts)} 个 abstracts")
                return True
            except (json.JSONDecodeError, Exception) as e:
                print(f"⚠ 文件存在但读取失败: {e}，继续等待...")
        
        print(f"等待中... ({check_interval} 秒后重试)")
        time.sleep(check_interval)


def build_vec_db_with_abstracts(
    chunks_file: str,
    chunk_metadata_file: str,
    abstracts_file: str,
    abstracts_metadata_file: str,
    vec_db_key: str = "aalcr"
):
    """
    构建向量数据库（包含chunks和abstracts）
    
    Returns:
        (vec_db, table_name)
    """
    print("\n" + "=" * 80)
    print("构建向量数据库（包含chunks和abstracts）...")
    print("=" * 80)
    
    vec_db_cache_dir = "./vec_db_cache"
    os.makedirs(vec_db_cache_dir, exist_ok=True)
    vec_db_path = os.path.join(vec_db_cache_dir, f"{vec_db_key}.db")
    
    # 检查是否已存在（向量数据库已重建完成，直接使用）
    if os.path.exists(vec_db_path) and os.path.isdir(vec_db_path):
        print(f"✓ 向量数据库已存在，直接加载: {vec_db_path}")
        vec_db = load_vec_db(vec_db_key, vec_db_path)
        table_name = "default_table"
        if hasattr(load_vec_db, '_db_table_map'):
            table_name = load_vec_db._db_table_map.get(id(vec_db), table_name)
        else:
            keys = vec_db.get_all_keys()
            table_name = keys[0] if keys else "default_table"
        return vec_db, table_name
    
    print("⚠ 向量数据库不存在，需要先构建向量数据库")
    print("正在构建向量数据库（使用新的英文abstracts）...")
    
    # 加载chunks和abstracts
    print("  加载chunks...")
    with open(chunks_file, 'r', encoding='utf-8') as f:
        chunks = json.load(f)
    print(f"  ✓ 加载了 {len(chunks)} 个chunks")
    
    print("  加载abstracts...")
    with open(abstracts_file, 'r', encoding='utf-8') as f:
        abstracts = json.load(f)
    print(f"  ✓ 加载了 {len(abstracts)} 个abstracts")
    
    # 加载元数据
    with open(chunk_metadata_file, 'r', encoding='utf-8') as f:
        chunk_metadata = json.load(f)
    
    with open(abstracts_metadata_file, 'r', encoding='utf-8') as f:
        abstracts_metadata = json.load(f)
    
    # 准备items：chunks + abstracts
    print("  准备items（chunks + abstracts）...")
    items = []
    
    # 添加raw chunks
    for chunk_id, (chunk_text, chunk_meta) in enumerate(zip(chunks, chunk_metadata)):
        items.append({
            "text": chunk_text,
            "meta": {
                "type": "raw_chunk",
                "chunk_id": chunk_id,
                **chunk_meta  # 包含source等信息
            }
        })
    
    # 添加abstracts（tree_nodes）
    for abstract_id, (abstract_text, abstract_meta) in enumerate(zip(abstracts, abstracts_metadata)):
        source = abstract_meta.get('source', {})
        # 构建source_file字段（用于分组）- 改为按文件夹分组（document_category + document_set_id）
        filename = source.get('filename', 'unknown')
        doc_category = source.get('document_category', 'unknown')
        doc_set_id = source.get('document_set_id', 'unknown')
        # 按文件夹分组：只使用document_category和document_set_id，不包含filename
        source_file = f"{doc_category}__{doc_set_id}"
        
        items.append({
            "text": abstract_text,
            "meta": {
                "type": "tree_node",
                "pair_id": abstract_id,  # 使用abstract_id作为pair_id
                "abstract_id": abstract_id,
                "chunk_ids": abstract_meta.get('chunk_ids', []),
                "source_file": source_file,  # 用于分组（按文件夹）
                "filename": filename,  # 保留filename信息
                **source  # 包含其他source信息
            }
        })
    
    print(f"  ✓ 准备了 {len(items)} 个items（{len(chunks)} 个chunks + {len(abstracts)} 个abstracts）")
    
    # 构建向量数据库
    print("  生成embeddings并保存到数据库...")
    embed_model = get_embed_model()
    dim = embed_model.get_sentence_embedding_dimension()
    
    from lab_1806_vec_db import VecDB as RagVecDB
    os.makedirs(vec_db_path, exist_ok=True)
    vec_db = RagVecDB(vec_db_path)
    table_name = "default_table"
    vec_db.create_table_if_not_exists(table_name, dim)
    
    batch_size = 64
    for i in tqdm(range(0, len(items), batch_size), desc="构建向量数据库"):
        i_end = min(len(items), i + batch_size)
        batch = items[i:i_end]
        texts = [it["text"] for it in batch]
        vecs = embed_model.encode(texts, normalize_embeddings=True)
        vec_list = vecs.tolist()
        metadata_list = [
            {
                "content": it["text"][:1000] if len(it["text"]) > 1000 else it["text"],
                "title": it["text"][:200] if len(it["text"]) > 200 else it["text"],
                **{k: str(v) for k, v in it["meta"].items()}
            }
            for it in batch
        ]
        vec_db.batch_add(table_name, vec_list, metadata_list)
    
    vec_db.force_save()
    print(f"✓ 向量数据库构建完成: {vec_db_path}")
    
    # 保存表名映射
    if not hasattr(load_vec_db, '_db_table_map'):
        load_vec_db._db_table_map = {}
    load_vec_db._db_table_map[id(vec_db)] = table_name
    
    return vec_db, table_name


def build_aalcr_trees(
    abstracts_file: str = "./extracted_data/aalcr/aalcr_abstracts.json",
    metadata_file: str = "./extracted_data/aalcr/aalcr_abstracts_metadata.json",
    chunks_file: str = "./extracted_data/aalcr/aalcr_chunks.json",
    chunk_metadata_file: str = "./extracted_data/aalcr/aalcr_chunk_metadata.json",
    entities_file: str = "./extracted_data/aalcr/aalcr_entities.txt",
    max_abstracts_per_tree: int = 1000,
    model_name: str = "ep-20260102150801-7xrth"
):
    """
    为 AA-LCR 数据集构建 Abstract Trees
    
    Args:
        abstracts_file: abstract 文件路径
        metadata_file: abstract 元数据文件路径
        chunks_file: chunks 文件路径
        chunk_metadata_file: chunk 元数据文件路径
        entities_file: 实体文件路径
        max_abstracts_per_tree: 每棵树最多包含的 abstracts 数量
        model_name: LLM 模型名称
    """
    print("=" * 80)
    print("为 AA-LCR 数据集构建 Abstract Trees")
    print("=" * 80)
    
    # Step 1: 等待 abstract 生成完成
    wait_for_abstracts_completion(abstracts_file)
    
    # Step 2: 构建向量数据库（包含chunks和abstracts）
    vec_db, table_name = build_vec_db_with_abstracts(
        chunks_file,
        chunk_metadata_file,
        abstracts_file,
        metadata_file,
        vec_db_key="aalcr"
    )
    
    # Step 3: 加载实体列表
    print("\n" + "=" * 80)
    print("加载实体列表...")
    print("=" * 80)
    
    entities_list = []
    if os.path.exists(entities_file):
        with open(entities_file, 'r', encoding='utf-8') as f:
            for line in f:
                entity = line.strip()
                if entity:
                    entities_list.append(entity)
        print(f"✓ 加载了 {len(entities_list)} 个实体")
    else:
        print(f"✗ 实体文件不存在: {entities_file}")
        return
    
    # Step 4: 使用 build_abstract_forest_and_entity_mapping 建树
    # 这个函数会自动从向量数据库读取abstracts并建树
    print("\n" + "=" * 80)
    print("构建 AbstractForest 并建立实体到 Abstract 的映射...")
    print("=" * 80)
    
    # 设置模型名称和MAX_ABSTRACTS_PER_TREE（用于建树）
    os.environ['MODEL_NAME'] = model_name
    os.environ['MAX_ABSTRACTS_PER_TREE'] = str(max_abstracts_per_tree)
    
    # 使用 build_abstract_forest_and_entity_mapping 建树
    # 这个函数会：
    # 1. 从向量数据库读取abstracts
    # 2. 按文件分组（如果abstracts超过限制，会自动分割成多棵树）
    # 3. 为每个组构建AbstractTree（调用API建立层级关系）
    # 4. 建立实体到Abstract的映射（通过chunks）
    from trag_tree.build import build_abstract_forest_and_entity_mapping
    
    abstract_forest, entity_to_abstract_map, entity_abstract_address_map = build_abstract_forest_and_entity_mapping(
        vec_db,
        entities_list,
        table_name=table_name
    )
    
    print(f"\n✓ AbstractForest 构建完成，包含 {len(abstract_forest)} 棵树")
    
    # Step 5: 初始化并更新 Cuckoo Filter
    print("\n" + "=" * 80)
    print("初始化并更新 Cuckoo Filter...")
    print("=" * 80)
    
    try:
        # 估算需要的容量
        estimated_size = len(entity_to_abstract_map) * 2  # 预留一些空间
        hash.change_filter(estimated_size)
        print(f"✓ Cuckoo Filter 已初始化（容量: {estimated_size}）")
        
        # 更新 Cuckoo Filter
        print("正在更新 Cuckoo Filter...")
        update_cuckoo_filter_with_abstract_addresses(entity_to_abstract_map)
        print("✓ Cuckoo Filter 已更新")
    except Exception as e:
        print(f"⚠ Cuckoo Filter 更新失败: {e}")
        import traceback
        traceback.print_exc()
    
    # Step 6: 保存结果
    print("\n" + "=" * 80)
    print("保存结果...")
    print("=" * 80)
    
    output_dir = os.path.dirname(abstracts_file)
    
    # 保存树信息
    tree_info = []
    for i, tree in enumerate(abstract_forest):
        tree_info.append({
            "tree_index": i,
            "num_abstracts": len(tree.get_all_nodes())
        })
    
    tree_info_file = os.path.join(output_dir, "aalcr_tree_info.json")
    with open(tree_info_file, 'w', encoding='utf-8') as f:
        json.dump(tree_info, f, ensure_ascii=False, indent=2)
    print(f"✓ 树信息已保存到: {tree_info_file}")
    
    # 保存实体到 Abstract 映射（用于调试）
    entity_map_file = os.path.join(output_dir, "aalcr_entity_to_abstract_map.json")
    # 转换为可序列化格式
    entity_map_serializable = {
        entity: [node.get_pair_id() for node in nodes]
        for entity, nodes in entity_to_abstract_map.items()
    }
    with open(entity_map_file, 'w', encoding='utf-8') as f:
        json.dump(entity_map_serializable, f, ensure_ascii=False, indent=2)
    print(f"✓ 实体映射已保存到: {entity_map_file}")
    
    print("\n" + "=" * 80)
    print("构建完成！")
    print("=" * 80)
    print(f"  - 总树数: {len(abstract_forest)}")
    print(f"  - 总实体数: {len(entity_to_abstract_map)}")
    print(f"  - 有映射的实体数: {sum(1 for v in entity_to_abstract_map.values() if v)}")
    print(f"  - 向量数据库: ./vec_db_cache/aalcr.db")
    print(f"  - Cuckoo Filter: 已更新")
    
    # 保存AbstractForest到缓存（供benchmark使用）
    import pickle
    abstract_cache_dir = "./abstract_forest_cache"
    os.makedirs(abstract_cache_dir, exist_ok=True)
    cache_file_path = f"{abstract_cache_dir}/abstract_forest_aalcr.pkl"
    
    print(f"\n正在保存AbstractForest到缓存: {cache_file_path}")
    try:
        import sys
        # 增加递归深度限制以支持深层树结构
        original_recursion_limit = sys.getrecursionlimit()
        sys.setrecursionlimit(max(original_recursion_limit, 10000))
        
        try:
            with open(cache_file_path, 'wb') as f:
                # 使用protocol=4支持更大的对象
                pickle.dump({
                    'abstract_forest': abstract_forest,
                    'entity_to_abstract_map': entity_to_abstract_map,
                    'entity_abstract_address_map': entity_abstract_address_map,
                    'entities_count': len(entities_list)
                }, f, protocol=pickle.HIGHEST_PROTOCOL)
            print(f"✓ AbstractForest已保存到缓存: {cache_file_path}")
        finally:
            # 恢复原始递归深度限制
            sys.setrecursionlimit(original_recursion_limit)
    except Exception as e:
        print(f"⚠ 保存缓存失败: {e}，但不影响运行")
        import traceback
        traceback.print_exc()


def main():
    import argparse
    
    parser = argparse.ArgumentParser(
        description="为 AA-LCR 数据集构建 Abstract Trees"
    )
    
    parser.add_argument('--abstracts-file', type=str,
                       default='./extracted_data/aalcr/aalcr_abstracts.json',
                       help='Abstract 文件路径')
    parser.add_argument('--metadata-file', type=str,
                       default='./extracted_data/aalcr/aalcr_abstracts_metadata.json',
                       help='Abstract 元数据文件路径')
    parser.add_argument('--chunks-file', type=str,
                       default='./extracted_data/aalcr/aalcr_chunks.json',
                       help='Chunks 文件路径')
    parser.add_argument('--chunk-metadata-file', type=str,
                       default='./extracted_data/aalcr/aalcr_chunk_metadata.json',
                       help='Chunk 元数据文件路径')
    parser.add_argument('--entities-file', type=str,
                       default='./extracted_data/aalcr/aalcr_entities.txt',
                       help='实体文件路径')
    parser.add_argument('--max-abstracts-per-tree', type=int, default=1000,
                       help='每棵树最多包含的 abstracts 数量（默认：1000）')
    parser.add_argument('--model-name', type=str,
                       default='ep-20260102150801-7xrth',
                       help='LLM 模型名称')
    
    args = parser.parse_args()
    
    build_aalcr_trees(
        abstracts_file=args.abstracts_file,
        metadata_file=args.metadata_file,
        chunks_file=args.chunks_file,
        chunk_metadata_file=args.chunk_metadata_file,
        entities_file=args.entities_file,
        max_abstracts_per_tree=args.max_abstracts_per_tree,
        model_name=args.model_name
    )


if __name__ == "__main__":
    main()
