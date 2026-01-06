#!/usr/bin/env python
"""
从向量数据库加载已构建的AbstractForest并保存到缓存
（用于benchmark直接加载，避免重新构建）
"""

import os
import sys
import json
import pickle
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from rag_base.build_index import load_vec_db
from trag_tree.build import build_abstract_forest_and_entity_mapping

def load_and_save_cache():
    """从向量数据库加载AbstractForest并保存到缓存"""
    
    print("=" * 80)
    print("从向量数据库加载AbstractForest并保存到缓存")
    print("=" * 80)
    
    # 加载向量数据库
    vec_db_key = "aalcr"
    vec_db_path = "./vec_db_cache/"
    print("正在加载向量数据库...")
    vec_db = load_vec_db(vec_db_key, vec_db_path)
    print(f"✓ 向量数据库加载完成")
    
    # 获取表名
    from rag_base import build_index
    db_id = id(vec_db)
    table_name = None
    if hasattr(build_index.load_vec_db, '_db_table_map'):
        table_name = build_index.load_vec_db._db_table_map.get(db_id)
    if table_name is None:
        keys = vec_db.get_all_keys()
        table_name = keys[0] if keys else "default_table"
    print(f"✓ 表名: {table_name}")
    
    # 加载实体列表
    entities_file = "./extracted_data/aalcr/aalcr_entities.txt"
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
    
    # 从向量数据库构建AbstractForest
    # 注意：这会重新构建树结构，但由于API可能失败，会使用简单策略（平铺结构）
    print("\n正在从向量数据库构建AbstractForest...")
    print("（如果API调用失败，将使用简单策略，不会影响功能）")
    os.environ['MAX_ABSTRACTS_PER_TREE'] = '1000'
    
    abstract_forest, entity_to_abstract_map, entity_abstract_address_map = \
        build_abstract_forest_and_entity_mapping(
            vec_db,
            entities_list,
            table_name=table_name
        )
    
    print(f"✓ AbstractForest构建完成，包含 {len(abstract_forest)} 个AbstractTree")
    
    # 保存到缓存
    abstract_cache_dir = "./abstract_forest_cache"
    os.makedirs(abstract_cache_dir, exist_ok=True)
    cache_file_path = f"{abstract_cache_dir}/abstract_forest_aalcr.pkl"
    
    print(f"\n正在保存AbstractForest到缓存: {cache_file_path}")
    try:
        with open(cache_file_path, 'wb') as f:
            pickle.dump({
                'abstract_forest': abstract_forest,
                'entity_to_abstract_map': entity_to_abstract_map,
                'entity_abstract_address_map': entity_abstract_address_map,
                'entities_count': len(entities_list)
            }, f)
        print(f"✓ AbstractForest已保存到缓存: {cache_file_path}")
        
        # 验证缓存文件
        file_size = os.path.getsize(cache_file_path)
        print(f"✓ 缓存文件大小: {file_size / 1024 / 1024:.2f} MB")
        
        # 验证缓存内容
        print("\n验证缓存文件...")
        with open(cache_file_path, 'rb') as f:
            cached_data = pickle.load(f)
        print(f"✓ 缓存验证成功:")
        print(f"  - AbstractForest: {len(cached_data['abstract_forest'])} 棵树")
        print(f"  - 实体映射: {len(cached_data['entity_to_abstract_map'])} 个实体")
        print(f"  - 实体数量: {cached_data['entities_count']}")
        
    except Exception as e:
        print(f"✗ 保存缓存失败: {e}")
        import traceback
        traceback.print_exc()
        return
    
    print("\n" + "=" * 80)
    print("完成！现在benchmark可以直接从缓存加载AbstractForest了")
    print("=" * 80)

if __name__ == "__main__":
    load_and_save_cache()


