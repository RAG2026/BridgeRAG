#!/usr/bin/env python
"""从已有的chunks和abstracts构建AA-LCR向量数据库（不重新生成abstracts）"""

import sys
import json
import os
from pathlib import Path
from tqdm import tqdm

sys.path.insert(0, str(Path(__file__).parent))

from lab_1806_vec_db import VecDB as RagVecDB
from rag_base.embed_model import get_embed_model

def build_vec_db_from_existing():
    """从已有的chunks和abstracts构建向量数据库"""
    print("=" * 80)
    print("从已有的chunks和abstracts构建向量数据库")
    print("=" * 80)
    
    vec_db_key = "aalcr"
    vec_db_path = "./vec_db_cache/aalcr.db"
    
    # 加载chunks
    chunks_file = "./extracted_data/aalcr/aalcr_chunks.json"
    chunks_metadata_file = "./extracted_data/aalcr/aalcr_chunk_metadata.json"
    
    print(f"\n1. 加载chunks...")
    with open(chunks_file, 'r', encoding='utf-8') as f:
        chunks = json.load(f)
    print(f"   ✓ 加载了 {len(chunks)} 个chunks")
    
    with open(chunks_metadata_file, 'r', encoding='utf-8') as f:
        chunks_metadata = json.load(f)
    print(f"   ✓ 加载了 {len(chunks_metadata)} 个chunk metadata")
    
    # 加载abstracts
    abstracts_file = "./extracted_data/aalcr/aalcr_abstracts.json"
    abstracts_metadata_file = "./extracted_data/aalcr/aalcr_abstracts_metadata.json"
    
    print(f"\n2. 加载abstracts...")
    with open(abstracts_file, 'r', encoding='utf-8') as f:
        abstracts = json.load(f)
    print(f"   ✓ 加载了 {len(abstracts)} 个abstracts")
    
    with open(abstracts_metadata_file, 'r', encoding='utf-8') as f:
        abstracts_metadata = json.load(f)
    print(f"   ✓ 加载了 {len(abstracts_metadata)} 个abstract metadata")
    
    # 准备items：chunks + abstracts
    print(f"\n3. 准备items（chunks + abstracts）...")
    items = []
    
    # 添加raw chunks
    for i, (chunk_text, chunk_meta) in enumerate(zip(chunks, chunks_metadata)):
        items.append({
            "text": chunk_text,
            "meta": {
                "type": "raw_chunk",
                "chunk_id": chunk_meta.get("chunk_id", i),
                **{k: v for k, v in chunk_meta.items() if k != "chunk_id"}
            }
        })
    
    # 添加tree nodes (abstracts)
    for i, (abstract_text, abstract_meta) in enumerate(zip(abstracts, abstracts_metadata)):
        items.append({
            "text": abstract_text,
            "meta": {
                "type": "tree_node",
                "pair_id": abstract_meta.get("pair_id", i),
                "chunk_ids": abstract_meta.get("chunk_ids", []),
                **{k: v for k, v in abstract_meta.items() if k not in ["pair_id", "chunk_ids"]}
            }
        })
    
    print(f"   ✓ 准备了 {len(items)} 个items（{len(chunks)} 个chunks + {len(abstracts)} 个abstracts）")
    
    # 加载embedding模型
    print(f"\n4. 加载embedding模型...")
    model = get_embed_model()
    dim = model.get_sentence_embedding_dimension()
    print(f"   ✓ Embedding模型加载完成，维度: {dim}")
    
    # 创建向量数据库
    print(f"\n5. 创建向量数据库...")
    os.makedirs(vec_db_path, exist_ok=True)
    db = RagVecDB(vec_db_path)
    table_name = "default_table"
    db.create_table_if_not_exists(table_name, dim)
    print(f"   ✓ 向量数据库表 '{table_name}' 创建完成")
    
    # 生成embeddings并保存
    print(f"\n6. 生成embeddings并保存到数据库...")
    batch_size = 64
    total_batches = (len(items) + batch_size - 1) // batch_size
    print(f"   共 {len(items)} 个items，分 {total_batches} 批处理")
    
    for i in tqdm(range(0, len(items), batch_size), desc="处理批次"):
        i_end = min(len(items), i + batch_size)
        batch = items[i:i_end]
        texts = [it["text"] for it in batch]
        vecs = model.encode(texts, normalize_embeddings=True)
        vec_list = vecs.tolist()
        
        metadata_list = [
            {
                "content": it["text"][:1000] if len(it["text"]) > 1000 else it["text"],
                "title": it["text"][:200] if len(it["text"]) > 200 else it["text"],
                **{k: str(v) for k, v in it["meta"].items()},
            }
            for it in batch
        ]
        db.batch_add(table_name, vec_list, metadata_list)
    
    # 保存数据库
    print(f"\n7. 保存数据库...")
    db.force_save()
    print(f"   ✓ 数据库已保存到 {vec_db_path}")
    
    # 验证
    print(f"\n8. 验证数据库...")
    keys = db.get_all_keys()
    print(f"   向量数据库表: {keys}")
    if table_name in keys:
        table_len = db.get_len(table_name)
        print(f"   表 '{table_name}' 包含 {table_len} 个向量")
        print(f"   ✓ 向量数据库构建成功！")
        return True
    else:
        print(f"   ✗ 表 '{table_name}' 不存在")
        return False


if __name__ == "__main__":
    success = build_vec_db_from_existing()
    if success:
        print("\n" + "=" * 80)
        print("✓ 向量数据库构建完成！")
        print("=" * 80)
    else:
        print("\n" + "=" * 80)
        print("✗ 向量数据库构建失败")
        print("=" * 80)
        sys.exit(1)

