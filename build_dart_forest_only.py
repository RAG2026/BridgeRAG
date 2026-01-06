#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
为DART构建AbstractForest（仅构建树结构，不重新生成abstracts）
1. 从向量数据库加载已存在的abstracts
2. 使用LLM构建AbstractForest（按source_file分组，每个source一个tree）
3. 建立entity→abstract映射并更新Cuckoo Filter
"""

import os
import sys
from rag_base.build_index import load_vec_db
from trag_tree import build
from benchmark.extract_entities_and_chunks import build_entities_file_from_dataset
from build_forest_from_new_data import convert_entities_txt_to_csv

def main():
    print("=" * 80)
    print("DART: 构建AbstractForest（使用已有abstracts）")
    print("=" * 80)
    print()
    
    base_dir = os.getcwd()
    extracted_data_dir = os.path.join(base_dir, "extracted_data")
    
    vec_db_key = "dart"
    vec_db_path = f"vec_db_cache/{vec_db_key}.db"
    chunks_file = os.path.join(extracted_data_dir, "dart_chunks.txt")
    entities_txt = os.path.join(extracted_data_dir, "dart_entities_list.txt")
    entities_csv = os.path.join(base_dir, "dart_entities_file.csv")
    
    # 步骤1: 检查向量数据库
    print("步骤1: 检查向量数据库...")
    if not os.path.exists(vec_db_path):
        print(f"  ✗ 错误: 向量数据库不存在: {vec_db_path}")
        print(f"  请先运行 build_dart_vec_db.py 生成abstracts和向量数据库")
        return False
    
    print(f"  ✓ 向量数据库存在: {vec_db_path}")
    vec_db = load_vec_db(vec_db_key, "vec_db_cache/")
    
    # 获取表名
    from rag_base import build_index
    db_id = id(vec_db)
    table_name = None
    if hasattr(build_index.load_vec_db, '_db_table_map'):
        table_name = build_index.load_vec_db._db_table_map.get(db_id)
    if not table_name:
        keys = vec_db.get_all_keys()
        table_name = keys[0] if keys else "default_table"
    
    print(f"  使用表名: {table_name}")
    
    # 检查向量数据库内容
    print(f"  正在检查向量数据库内容...")
    try:
        all_data = vec_db.extract_data(table_name)
        chunks_in_db = sum(1 for vec, meta in all_data if dict(meta).get("type") == "raw_chunk")
        abstracts_in_db = sum(1 for vec, meta in all_data if dict(meta).get("type") == "tree_node")
        
        print(f"  ✓ 向量数据库包含:")
        print(f"    - Chunks: {chunks_in_db:,} 个")
        print(f"    - Abstracts: {abstracts_in_db:,} 个")
        
        if abstracts_in_db == 0:
            print(f"  ✗ 错误: 向量数据库中没有abstracts")
            print(f"  请先运行 build_dart_vec_db.py 生成abstracts")
            return False
        
        print(f"  ✓ Abstracts已存在，可以构建AbstractForest")
        
    except Exception as e:
        print(f"  ✗ 错误: 无法读取向量数据库: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    print()
    
    # 步骤2: 读取实体列表
    print("步骤2: 读取实体列表...")
    if not os.path.exists(entities_txt):
        print(f"  ⚠ 实体列表文件不存在，正在重新提取...")
        if not os.path.exists(chunks_file):
            print(f"  ✗ 错误: Chunks文件不存在: {chunks_file}")
            return False
        
        # 读取chunks
        chunks = []
        with open(chunks_file, 'r', encoding='utf-8') as f:
            current_chunk = []
            for line in f:
                if line.startswith('# Chunk'):
                    if current_chunk:
                        chunks.append('\n'.join(current_chunk))
                        current_chunk = []
                else:
                    current_chunk.append(line.rstrip())
            if current_chunk:
                chunks.append('\n'.join(current_chunk))
        
        # 使用spacy提取实体
        entities_output_path = entities_txt.replace('_entities_list.txt', '_entities_file.csv')
        entities_file = build_entities_file_from_dataset(
            chunks_file,
            entities_output_path,
            dataset_type="dart",
            chunks=chunks
        )
        
        # 确保实体文件在正确位置
        if entities_file and os.path.exists(entities_file):
            if entities_file != entities_txt:
                os.makedirs(os.path.dirname(entities_txt) or '.', exist_ok=True)
                if os.path.exists(entities_txt):
                    os.remove(entities_txt)
                import shutil
                shutil.move(entities_file, entities_txt)
                print(f"  ✓ 实体文件已移动到: {entities_txt}")
    
    if not os.path.exists(entities_txt):
        print(f"  ✗ 错误: 实体列表文件不存在: {entities_txt}")
        return False
    
    # 读取实体列表
    entities_list = []
    with open(entities_txt, 'r', encoding='utf-8') as f:
        for line in f:
            entity = line.strip()
            if entity:
                entities_list.append(entity)
    
    print(f"  ✓ 读取了 {len(entities_list):,} 个实体")
    
    # 转换实体文件格式为CSV（如果需要）
    if not os.path.exists(entities_csv):
        print(f"  正在转换实体文件为CSV格式...")
        convert_entities_txt_to_csv(entities_txt, entities_csv)
        if os.path.exists(entities_csv):
            print(f"  ✓ 实体CSV文件已生成: {entities_csv}")
        else:
            print(f"  ⚠ 警告: 实体CSV文件未生成，但继续执行")
    else:
        print(f"  ✓ 实体CSV文件已存在: {entities_csv}")
    
    print()
    
    # 步骤3: 构建AbstractForest（按source_file分组，每个source一个tree）
    print("步骤3: 构建AbstractForest（使用LLM建立层级关系）...")
    print(f"  这将为每个source文件构建一个AbstractTree")
    print(f"  使用LLM分析所有abstracts之间的层级关系（全局视角）...")
    
    abstract_forest, entity_to_abstract_map, entity_abstract_address_map = build.build_abstract_forest_and_entity_mapping(
        vec_db,
        entities_list,
        table_name=table_name
    )
    
    total_abstracts = sum(len(tree.get_all_nodes()) for tree in abstract_forest)
    total_entity_mappings = sum(len(nodes) for nodes in entity_to_abstract_map.values())
    
    print(f"  ✓ AbstractForest构建完成:")
    print(f"    - AbstractTree数量: {len(abstract_forest)}")
    print(f"    - 总abstracts数量: {total_abstracts:,}")
    print(f"    - 实体映射数量: {total_entity_mappings:,}")
    print(f"    - 有映射的实体数量: {sum(1 for nodes in entity_to_abstract_map.values() if nodes)}")
    
    print()
    
    # 步骤4: 保存AbstractForest缓存
    print("步骤4: 保存AbstractForest缓存...")
    cache_dir = "abstract_forest_cache"
    os.makedirs(cache_dir, exist_ok=True)
    cache_file = os.path.join(cache_dir, f"abstract_forest_{vec_db_key}.pkl")
    
    import pickle
    cached_data = {
        'abstract_forest': abstract_forest,
        'entity_to_abstract_map': entity_to_abstract_map,
        'entity_abstract_address_map': entity_abstract_address_map,
        'table_name': table_name
    }
    
    with open(cache_file, 'wb') as f:
        pickle.dump(cached_data, f)
    
    print(f"  ✓ AbstractForest缓存已保存: {cache_file}")
    
    print()
    print("=" * 80)
    print("DART AbstractForest构建完成！")
    print("=" * 80)
    print()
    print("总结:")
    print(f"  - Chunks: {chunks_in_db:,} 个")
    print(f"  - 实体: {len(entities_list):,} 个")
    print(f"  - Abstracts: {abstracts_in_db:,} 个（向量数据库中）")
    print(f"  - AbstractTrees: {len(abstract_forest)} 个")
    print(f"  - 总AbstractNodes: {total_abstracts:,} 个")
    print(f"  - 实体映射: {total_entity_mappings:,} 个")
    print("=" * 80)
    
    return True

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)


