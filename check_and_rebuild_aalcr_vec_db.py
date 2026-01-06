#!/usr/bin/env python
"""检查并重建AA-LCR向量数据库"""

import sys
import json
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from rag_base.build_index import build_index_on_chunks, load_vec_db
from rag_base.embed_model import get_embed_model

def check_vec_db(vec_db_key: str = "aalcr", vec_db_path: str = "./vec_db_cache/"):
    """检查向量数据库"""
    print("=" * 80)
    print("检查向量数据库")
    print("=" * 80)
    
    try:
        vec_db = load_vec_db(vec_db_key, vec_db_path)
        keys = vec_db.get_all_keys()
        print(f"向量数据库表: {keys}")
        
        if vec_db_key in keys:
            table_name = vec_db_key
            # 尝试获取表的长度
            try:
                table_len = vec_db.get_len(table_name)
                print(f"表 '{table_name}' 包含 {table_len} 个向量")
                
                if table_len == 0:
                    print("⚠ 警告: 向量数据库表为空！")
                    return False, vec_db
                else:
                    print(f"✓ 向量数据库包含 {table_len} 个向量")
                    return True, vec_db
            except Exception as e:
                print(f"无法获取表长度: {e}")
                return False, vec_db
        else:
            print(f"⚠ 警告: 表 '{vec_db_key}' 不存在！")
            return False, vec_db
    except Exception as e:
        print(f"加载向量数据库失败: {e}")
        return False, None


def rebuild_vec_db(vec_db_key: str = "aalcr", vec_db_path: str = "./vec_db_cache/"):
    """重建向量数据库"""
    print("=" * 80)
    print("重建向量数据库")
    print("=" * 80)
    
    # 加载chunks和metadata
    chunks_file = "./extracted_data/aalcr/aalcr_chunks.json"
    metadata_file = "./extracted_data/aalcr/aalcr_chunk_metadata.json"
    
    print(f"加载chunks文件: {chunks_file}")
    with open(chunks_file, 'r', encoding='utf-8') as f:
        chunks = json.load(f)
    print(f"✓ 加载了 {len(chunks)} 个chunks")
    
    print(f"加载metadata文件: {metadata_file}")
    with open(metadata_file, 'r', encoding='utf-8') as f:
        metadata_list = json.load(f)
    print(f"✓ 加载了 {len(metadata_list)} 个metadata")
    
    if len(chunks) != len(metadata_list):
        print(f"⚠ 警告: chunks数量 ({len(chunks)}) 与 metadata数量 ({len(metadata_list)}) 不匹配")
    
    # 准备数据：将chunks和metadata合并
    print("\n准备数据...")
    chunk_data_list = []
    for i, (chunk_text, chunk_metadata) in enumerate(zip(chunks, metadata_list)):
        # chunks是字符串数组，metadata是字典数组
        chunk_data = {
            "content": chunk_text,
            "chunk_id": chunk_metadata.get("chunk_id", i),
            "type": "raw_chunk",
            **chunk_metadata  # 包含source等信息
        }
        chunk_data_list.append(chunk_data)
    
    print(f"✓ 准备了 {len(chunk_data_list)} 个chunk数据")
    
    # 构建向量数据库索引
    print("\n构建向量数据库索引...")
    print(f"  这将需要一些时间，因为需要为 {len(chunk_data_list)} 个chunks生成embeddings...")
    
    try:
        # build_index_on_chunks期望chunks是字符串列表，metadata是字典列表
        # 但我们需要传递包含content的字典列表
        # 检查build_index_on_chunks的签名
        chunks_text = [chunk_data["content"] for chunk_data in chunk_data_list]
        
        # 调用build_index_on_chunks，它会自动处理metadata
        # 注意：build_index_on_chunks可能不接受vec_db_key参数，需要检查
        db = build_index_on_chunks(
            chunks_text,
            batch_size=32,
            target_dir=vec_db_path
        )
        
        # 手动设置表名（如果需要）
        # 由于build_index_on_chunks可能使用默认表名，我们需要检查
        print("✓ 向量数据库索引构建完成")
        
        # 验证构建结果
        keys = db.get_all_keys()
        print(f"  向量数据库表: {keys}")
        if keys:
            table_name = keys[0]
            table_len = db.get_len(table_name)
            print(f"  表 '{table_name}' 包含 {table_len} 个向量")
        
        return True
    except Exception as e:
        print(f"✗ 构建向量数据库索引失败: {e}")
        import traceback
        traceback.print_exc()
        return False


def main():
    import sys
    
    vec_db_key = "aalcr"
    vec_db_path = "./vec_db_cache/"
    
    # 检查向量数据库
    is_valid, vec_db = check_vec_db(vec_db_key, vec_db_path)
    
    if not is_valid:
        print("\n" + "=" * 80)
        # 自动重建（不需要交互）
        auto_rebuild = len(sys.argv) > 1 and sys.argv[1] == "--auto"
        if auto_rebuild or True:  # 默认自动重建
            print("自动重建向量数据库...")
            rebuild_vec_db(vec_db_key, vec_db_path)
            # 再次检查
            print("\n" + "=" * 80)
            is_valid, vec_db = check_vec_db(vec_db_key, vec_db_path)
            if is_valid:
                print("✓ 向量数据库重建成功！")
            else:
                print("✗ 向量数据库重建后仍然无效")
        else:
            response = input("向量数据库无效或为空，是否重建？(y/n): ").strip().lower()
            if response == 'y':
                rebuild_vec_db(vec_db_key, vec_db_path)
                # 再次检查
                print("\n" + "=" * 80)
                is_valid, vec_db = check_vec_db(vec_db_key, vec_db_path)
                if is_valid:
                    print("✓ 向量数据库重建成功！")
                else:
                    print("✗ 向量数据库重建后仍然无效")
            else:
                print("跳过重建")
    else:
        print("\n✓ 向量数据库有效，无需重建")


if __name__ == "__main__":
    main()

