#!/usr/bin/env python
"""
为 AA-LCR 数据集构建 abstracts
- 对每个 txt 文件中的 chunks，每 5 个 chunks 构建 1 个 abstract
- 使用并发 API 调用构建
- 保存所有 abstracts
"""

import os
import json
import sys
from pathlib import Path
from typing import List, Dict, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed
import time

# 设置 API 配置（使用ARK API）
os.environ['ARK_API_KEY'] = os.environ.get('ARK_API_KEY') or "fb37da60-b6f8-4f33-a955-7b0e96c4af64"

from openai import OpenAI

# 初始化ARK API客户端
api_key = os.getenv('ARK_API_KEY')
client = OpenAI(
    base_url="https://ark.cn-beijing.volces.com/api/v3",
    api_key=api_key,
)

MODEL_NAME = "ep-20260102150801-7xrth"


def generate_abstract_for_chunks(chunks: List[str], pair_id: int, max_retries: int = 3) -> str:
    """
    为多个 chunks 生成一个 abstract
    
    Args:
        chunks: chunks 列表（最多 5 个）
        pair_id: abstract 的 ID
        max_retries: 最大重试次数
    
    Returns:
        生成的 abstract 文本，如果失败则抛出异常
    """
    # 合并 chunks
    combined_text = "\n\n".join(chunks)
    
    # 构建 prompt（使用英文，因为chunks是英文的）
    prompt = f"""Please generate a concise summary of the following text content, preserving key information:

{combined_text}

Summary:"""
    
    last_error = None
    for attempt in range(max_retries):
        try:
            # 使用ARK API格式
            response = client.responses.create(
                model=MODEL_NAME,
                input=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "input_text",
                                "text": prompt
                            }
                        ]
                    }
                ]
            )
            
            # 提取响应文本（ARK API格式）
            abstract_text = ""
            if response.output:
                for item in response.output:
                    if hasattr(item, 'type') and item.type == 'message' and hasattr(item, 'content'):
                        if item.content and len(item.content) > 0:
                            if hasattr(item.content[0], 'text'):
                                abstract_text = item.content[0].text
                                break
                    if not abstract_text and hasattr(item, 'text'):
                        abstract_text = item.text
                        break
            
            if not abstract_text and hasattr(response, 'output_text'):
                abstract_text = response.output_text
            
            if not abstract_text:
                raise ValueError("API返回的响应为空")
            
            return abstract_text.strip()
            
        except Exception as e:
            last_error = e
            if attempt < max_retries - 1:
                wait_time = (attempt + 1) * 2  # 递增等待时间：2秒、4秒、6秒
                print(f"  ⚠ Abstract {pair_id} 生成失败 (尝试 {attempt + 1}/{max_retries}): {e}，{wait_time}秒后重试...", flush=True)
                time.sleep(wait_time)
            else:
                # 最后一次尝试失败，抛出异常
                raise Exception(f"Abstract {pair_id} 生成失败，已重试 {max_retries} 次: {last_error}")


def generate_abstracts_concurrent(chunk_groups: List[Tuple[int, List[str]]], max_workers: int = 10) -> Dict[int, str]:
    """
    并发生成 abstracts
    
    Args:
        chunk_groups: [(pair_id, [chunks]), ...] 列表
        max_workers: 最大并发数
    
    Returns:
        {pair_id: abstract_text} 字典
    """
    results = {}
    completed_count = 0
    start_time = time.time()
    
    print(f"  使用并发模式生成 {len(chunk_groups)} 个abstracts（最大并发数: {max_workers}）...", flush=True)
    
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # 提交所有任务
        future_to_pair_id = {
            executor.submit(generate_abstract_for_chunks, chunks, pair_id): pair_id
            for pair_id, chunks in chunk_groups
        }
        
        # 收集结果
        failed_ids = []
        for future in as_completed(future_to_pair_id):
            pair_id = future_to_pair_id[future]
            try:
                abstract_text = future.result()
                results[pair_id] = abstract_text
                completed_count += 1
                
                # 每完成10个显示进度
                if completed_count % 10 == 0 or completed_count == len(chunk_groups):
                    elapsed = time.time() - start_time
                    speed = completed_count / elapsed if elapsed > 0 else 0
                    print(f"  ✓ 已完成 {completed_count}/{len(chunk_groups)} 个abstracts (速度: {speed:.2f} 个/秒)", flush=True)
                    
            except Exception as e:
                print(f"  ✗ Abstract {pair_id} 生成失败: {e}", flush=True)
                failed_ids.append(pair_id)
                # 不使用fallback，记录失败ID
    
    elapsed = time.time() - start_time
    success_count = len(results)
    failed_count = len(chunk_groups) - success_count
    print(f"  ✓ 并发生成完成，总耗时: {elapsed:.2f}秒", flush=True)
    print(f"  ✓ 成功: {success_count}/{len(chunk_groups)} 个，失败: {failed_count} 个", flush=True)
    if failed_count > 0:
        print(f"  ⚠ 失败的abstract IDs: {failed_ids[:20]}{'...' if len(failed_ids) > 20 else ''}", flush=True)
    
    return results


def build_abstracts_for_aalcr(
    chunks_file: str = "./extracted_data/aalcr/aalcr_chunks.json",
    metadata_file: str = "./extracted_data/aalcr/aalcr_chunk_metadata.json",
    output_dir: str = "./extracted_data/aalcr",
    chunks_per_abstract: int = 5,
    max_workers: int = 10
):
    """
    为 AA-LCR 数据集构建 abstracts
    
    Args:
        chunks_file: chunks JSON 文件路径
        metadata_file: chunk 元数据 JSON 文件路径
        output_dir: 输出目录
        chunks_per_abstract: 每个 abstract 包含的 chunks 数量（默认5）
        max_workers: 最大并发数
    """
    print("=" * 80)
    print("开始为 AA-LCR 数据集构建 abstracts")
    print("=" * 80)
    
    os.makedirs(output_dir, exist_ok=True)
    
    # 加载数据
    print("\n正在加载 chunks 和元数据...")
    with open(chunks_file, 'r', encoding='utf-8') as f:
        all_chunks = json.load(f)
    
    with open(metadata_file, 'r', encoding='utf-8') as f:
        all_metadata = json.load(f)
    
    print(f"✓ 加载了 {len(all_chunks)} 个 chunks")
    print(f"✓ 加载了 {len(all_metadata)} 条元数据")
    
    # 按文件分组 chunks
    print("\n正在按文件分组 chunks...")
    chunks_by_file = {}  # {file_key: [(chunk_id, chunk_text, metadata), ...]}
    
    for chunk_id, (chunk_text, metadata) in enumerate(zip(all_chunks, all_metadata)):
        source = metadata.get('source', {})
        filename = source.get('filename', 'unknown')
        doc_category = source.get('document_category', 'unknown')
        doc_set_id = source.get('document_set_id', 'unknown')
        
        # 使用文件唯一标识作为 key
        file_key = f"{doc_category}__{doc_set_id}__{filename}"
        
        if file_key not in chunks_by_file:
            chunks_by_file[file_key] = []
        
        chunks_by_file[file_key].append((chunk_id, chunk_text, metadata))
    
    print(f"✓ 找到 {len(chunks_by_file)} 个不同的文件")
    
    # 为每个文件生成 abstracts（每 5 个 chunks 一个 abstract）
    print(f"\n开始为每个文件生成 abstracts（每 {chunks_per_abstract} 个 chunks 一个 abstract）...")
    
    all_abstracts = []  # 存储所有 abstracts
    abstract_metadata = []  # 存储 abstract 元数据
    
    total_abstracts_needed = 0
    for file_key, file_chunks in chunks_by_file.items():
        num_abstracts = (len(file_chunks) + chunks_per_abstract - 1) // chunks_per_abstract
        total_abstracts_needed += num_abstracts
    
    print(f"  总共需要生成 {total_abstracts_needed} 个 abstracts")
    
    # 收集所有需要生成的 abstract groups
    all_chunk_groups = []
    abstract_id = 0
    
    for file_key, file_chunks in chunks_by_file.items():
        source_info = file_chunks[0][2].get('source', {})
        
        # 将 chunks 分组（每 chunks_per_abstract 个一组）
        for i in range(0, len(file_chunks), chunks_per_abstract):
            group_chunks = file_chunks[i:i+chunks_per_abstract]
            chunk_texts = [chunk_text for _, chunk_text, _ in group_chunks]
            chunk_ids = [chunk_id for chunk_id, _, _ in group_chunks]
            
            all_chunk_groups.append((abstract_id, chunk_texts, chunk_ids, source_info, file_key))
            abstract_id += 1
    
    print(f"  准备生成 {len(all_chunk_groups)} 个 abstract groups...")
    
    # 分批并发生成（避免一次性提交太多任务）
    batch_size = 50  # 每批处理 50 个
    all_abstracts_dict = {}
    
    for batch_start in range(0, len(all_chunk_groups), batch_size):
        batch_end = min(batch_start + batch_size, len(all_chunk_groups))
        batch_groups = all_chunk_groups[batch_start:batch_end]
        
        print(f"\n  处理批次 {batch_start + 1}-{batch_end}/{len(all_chunk_groups)}...")
        
        # 准备并发任务
        chunk_groups_for_api = [(aid, chunks) for aid, chunks, _, _, _ in batch_groups]
        
        # 并发生成
        batch_results = generate_abstracts_concurrent(chunk_groups_for_api, max_workers=max_workers)
        
        # 保存结果（只保存成功生成的abstracts）
        for abstract_id, chunk_texts, chunk_ids, source_info, file_key in batch_groups:
            if abstract_id in batch_results:
                abstract_text = batch_results[abstract_id]
                all_abstracts.append(abstract_text)
                all_abstracts_dict[abstract_id] = abstract_text
                
                # 保存元数据
                abstract_metadata.append({
                    "abstract_id": abstract_id,
                    "source": source_info,
                    "file_key": file_key,
                    "chunk_ids": chunk_ids,
                    "chunks_per_abstract": len(chunk_ids),
                    "abstract_length": len(abstract_text)
                })
            else:
                # 记录失败的abstract，但不使用fallback
                print(f"  ⚠ 跳过失败的abstract {abstract_id}，不会使用简单合并", flush=True)
    
    # 保存结果
    print("\n" + "=" * 80)
    print("保存 abstracts...")
    print("=" * 80)
    
    # 保存 abstracts
    abstracts_file = os.path.join(output_dir, "aalcr_abstracts.json")
    with open(abstracts_file, 'w', encoding='utf-8') as f:
        json.dump(all_abstracts, f, ensure_ascii=False, indent=2)
    print(f"✓ Abstracts 已保存到: {abstracts_file} (共 {len(all_abstracts)} 个)")
    
    # 保存 abstract 元数据
    abstracts_metadata_file = os.path.join(output_dir, "aalcr_abstracts_metadata.json")
    with open(abstracts_metadata_file, 'w', encoding='utf-8') as f:
        json.dump(abstract_metadata, f, ensure_ascii=False, indent=2)
    print(f"✓ Abstract 元数据已保存到: {abstracts_metadata_file} (共 {len(abstract_metadata)} 条)")
    
    # 打印统计信息
    print("\n" + "=" * 80)
    print("构建完成！统计信息:")
    print("=" * 80)
    print(f"  - 总文件数: {len(chunks_by_file)}")
    print(f"  - 总 chunks 数: {len(all_chunks)}")
    print(f"  - 总 abstracts 数: {len(all_abstracts)}")
    print(f"  - 平均每个文件的 abstracts 数: {len(all_abstracts) / len(chunks_by_file):.1f}")
    print(f"  - 平均每个 abstract 包含的 chunks 数: {sum(m['chunks_per_abstract'] for m in abstract_metadata) / len(abstract_metadata):.1f}")
    print("\n输出目录:", output_dir)


def main():
    import argparse
    
    parser = argparse.ArgumentParser(
        description="为 AA-LCR 数据集构建 abstracts",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    
    parser.add_argument('--chunks-file', type=str, default='./extracted_data/aalcr/aalcr_chunks.json',
                       help='Chunks JSON 文件路径')
    parser.add_argument('--metadata-file', type=str, default='./extracted_data/aalcr/aalcr_chunk_metadata.json',
                       help='Chunk 元数据 JSON 文件路径')
    parser.add_argument('--output-dir', type=str, default='./extracted_data/aalcr',
                       help='输出目录')
    parser.add_argument('--chunks-per-abstract', type=int, default=5,
                       help='每个 abstract 包含的 chunks 数量（默认：5）')
    parser.add_argument('--max-workers', type=int, default=10,
                       help='最大并发数（默认：10）')
    
    args = parser.parse_args()
    
    build_abstracts_for_aalcr(
        chunks_file=args.chunks_file,
        metadata_file=args.metadata_file,
        output_dir=args.output_dir,
        chunks_per_abstract=args.chunks_per_abstract,
        max_workers=args.max_workers
    )


if __name__ == "__main__":
    main()

