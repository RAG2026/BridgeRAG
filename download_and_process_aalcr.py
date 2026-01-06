#!/usr/bin/env python
"""
下载并处理 AA-LCR 数据集
- 从 Hugging Face 下载数据集
- 提取文章和 query-QA
- 使用 spacy 提取实体
- 用新方式提取 chunks（不满足长度就拼在后一段）
- 记录来自不同的论文集，方便后面生成 abstract 和建树
"""

import os
import sys
import json
import csv
import zipfile
from pathlib import Path
from typing import List, Dict, Set, Tuple, Optional
import shutil

# 添加项目路径
sys.path.insert(0, str(Path(__file__).parent))

try:
    from huggingface_hub import hf_hub_download
    import requests
    # 增加超时时间
    import os
    os.environ.setdefault('HF_HUB_TIMEOUT', '300')  # 5分钟超时
except ImportError:
    print("需要安装 huggingface_hub: pip install huggingface_hub")
    sys.exit(1)

import spacy


def download_aalcr_dataset(output_dir: str = "./datasets/aalcr", max_retries: int = 3) -> Tuple[str, str]:
    """
    从 Hugging Face 下载 AA-LCR 数据集
    
    Args:
        output_dir: 输出目录
        max_retries: 最大重试次数
    
    Returns:
        (csv_path, extracted_text_dir): CSV文件路径和提取文本目录路径
    """
    print("=" * 80)
    print("正在下载 AA-LCR 数据集...")
    print("=" * 80)
    
    os.makedirs(output_dir, exist_ok=True)
    
    # 下载 CSV 文件
    csv_path = os.path.join(output_dir, "AA-LCR_Dataset.csv")
    if not os.path.exists(csv_path):
        print("正在下载 AA-LCR_Dataset.csv...")
        for attempt in range(max_retries):
            try:
                downloaded_path = hf_hub_download(
                    repo_id="ArtificialAnalysis/AA-LCR",
                    filename="AA-LCR_Dataset.csv",
                    repo_type="dataset",
                    local_dir=output_dir
                )
                # 如果下载到子目录，移动到目标位置
                if downloaded_path != csv_path:
                    shutil.move(downloaded_path, csv_path)
                print(f"✓ CSV 文件已下载到: {csv_path}")
                break
            except Exception as e:
                if attempt < max_retries - 1:
                    print(f"  重试 {attempt + 1}/{max_retries}...")
                    import time
                    time.sleep(5)
                else:
                    print(f"✗ 下载 CSV 文件失败（已重试 {max_retries} 次）: {e}")
                    print("\n提示：如果网络连接有问题，您可以手动下载文件：")
                    print("  1. 访问 https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR")
                    print(f"  2. 下载 AA-LCR_Dataset.csv 到: {csv_path}")
                    raise
    else:
        print(f"✓ CSV 文件已存在: {csv_path}")
    
    # 下载提取的文本文件
    extracted_text_zip = os.path.join(output_dir, "AA-LCR_extracted-text.zip")
    extracted_text_dir = os.path.join(output_dir, "AA-LCR_extracted-text")
    
    if not os.path.exists(extracted_text_zip):
        print("正在下载 AA-LCR_extracted-text.zip...")
        for attempt in range(max_retries):
            try:
                downloaded_path = hf_hub_download(
                    repo_id="ArtificialAnalysis/AA-LCR",
                    filename="AA-LCR_extracted-text.zip",
                    repo_type="dataset",
                    local_dir=output_dir
                )
                # 如果下载到子目录，移动到目标位置
                if downloaded_path != extracted_text_zip:
                    shutil.move(downloaded_path, extracted_text_zip)
                print(f"✓ 文本文件压缩包已下载到: {extracted_text_zip}")
                break
            except Exception as e:
                if attempt < max_retries - 1:
                    print(f"  重试 {attempt + 1}/{max_retries}...")
                    import time
                    time.sleep(5)
                else:
                    print(f"✗ 下载文本文件压缩包失败（已重试 {max_retries} 次）: {e}")
                    print("\n提示：如果网络连接有问题，您可以手动下载文件：")
                    print("  1. 访问 https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR")
                    print(f"  2. 下载 AA-LCR_extracted-text.zip 到: {extracted_text_zip}")
                    raise
    else:
        print(f"✓ 文本文件压缩包已存在: {extracted_text_zip}")
    
    # 解压文本文件
    if not os.path.exists(extracted_text_dir):
        print("正在解压文本文件...")
        try:
            with zipfile.ZipFile(extracted_text_zip, 'r') as zip_ref:
                zip_ref.extractall(output_dir)
            print(f"✓ 文本文件已解压到: {extracted_text_dir}")
        except Exception as e:
            print(f"✗ 解压文本文件失败: {e}")
            raise
    else:
        print(f"✓ 文本文件目录已存在: {extracted_text_dir}")
    
    return csv_path, extracted_text_dir


def load_questions(csv_path: str) -> List[Dict]:
    """
    加载问题数据
    
    Returns:
        问题列表，每个问题包含 question_id, question, answer, document_category, 
        document_set_id, data_source_filenames 等字段
    """
    questions = []
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            # 解析 data_source_filenames 为有序列表
            if "data_source_filenames" in row and isinstance(row["data_source_filenames"], str):
                row["data_source_filenames"] = row["data_source_filenames"].split(";")
            
            # 解析 answer（可能包含分号分隔的多个答案）
            if "answer" in row and isinstance(row["answer"], str):
                row["answer"] = row["answer"].split(";")
            
            questions.append(row)
    
    print(f"✓ 加载了 {len(questions)} 个问题")
    return questions


def get_document_set(
    extracted_text_dir: str,
    document_category: str,
    document_set_id: str,
    data_source_filenames: List[str]
) -> List[Tuple[str, str]]:
    """
    获取文档集的文档内容
    
    Args:
        extracted_text_dir: 提取文本的根目录
        document_category: 文档类别（如 "Academia", "Company_Documents"）
        document_set_id: 文档集ID（如 "ac_markets"）
        data_source_filenames: 文件名列表（按顺序）
    
    Returns:
        [(filename, content), ...] 列表，保持文件顺序
    """
    # 尝试多个可能的路径结构
    possible_paths = [
        os.path.join(extracted_text_dir, "lcr", "lcr", document_category, document_set_id),
        os.path.join(extracted_text_dir, "lcr", document_category, document_set_id),
        os.path.join(extracted_text_dir, document_category, document_set_id),
    ]
    
    document_set_path = None
    for path in possible_paths:
        if os.path.exists(path):
            document_set_path = path
            break
    
    # 如果还是找不到，尝试搜索
    if not document_set_path:
        for root, dirs, files in os.walk(extracted_text_dir):
            if document_set_id in dirs:
                document_set_path = os.path.join(root, document_set_id)
                break
    
    if not document_set_path or not os.path.exists(document_set_path):
        print(f"⚠ 警告：找不到文档集路径: {document_category}/{document_set_id}")
        print(f"  尝试过的路径: {possible_paths}")
        return []
    
    document_texts = []
    for filename in data_source_filenames:
        document_path = os.path.join(document_set_path, filename.strip())
        if os.path.exists(document_path):
            with open(document_path, encoding="utf-8") as f:
                content = f.read()
                document_texts.append((filename.strip(), content))
        else:
            print(f"⚠ 警告：找不到文档文件: {document_path}")
    
    return document_texts


def extract_chunks_new_method(text: str, min_chunk_size: int = 200) -> List[str]:
    """
    新的 chunk 提取方式：按段落分割，不满足长度就拼在后一段
    
    Args:
        text: 输入文本
        min_chunk_size: 最小 chunk 大小（字符数）
    
    Returns:
        chunks 列表
    """
    # 按空行分割段落
    paragraphs = text.split("\n\n")
    
    chunks = []
    current_chunk = []
    current_length = 0
    
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        
        para_length = len(para)
        
        if current_length + para_length < min_chunk_size:
            # 当前 chunk 还不够长，继续添加段落
            current_chunk.append(para)
            current_length += para_length + 2  # +2 for "\n\n"
        else:
            # 当前 chunk 已经足够长，保存并开始新的 chunk
            if current_chunk:
                chunks.append("\n\n".join(current_chunk))
            current_chunk = [para]
            current_length = para_length
    
    # 处理最后一个 chunk
    if current_chunk:
        chunks.append("\n\n".join(current_chunk))
    
    # 后处理：如果最后一个 chunk 太短，合并到前一个
    if len(chunks) > 1 and len(chunks[-1]) < min_chunk_size:
        chunks[-2] = chunks[-2] + "\n\n" + chunks[-1]
        chunks.pop()
    
    return chunks


def extract_entities_with_spacy(text: str, nlp) -> Set[str]:
    """
    使用 spacy 提取实体
    
    Args:
        text: 输入文本
        nlp: spacy 模型
    
    Returns:
        实体集合
    """
    entities = set()
    
    # 限制文本长度以避免处理过长文本
    text_sample = text[:50000] if len(text) > 50000 else text
    
    doc = nlp(text_sample)
    
    # 提取所有命名实体
    for ent in doc.ents:
        # 保留常见的实体类型
        if ent.label_ in [
            "PERSON", "ORG", "GPE", "LOC", "EVENT", "WORK_OF_ART",
            "LAW", "LANGUAGE", "PRODUCT", "MONEY", "DATE", "TIME", "PERCENT",
            "PER", "MISC", "NORP", "FAC", "CARDINAL", "ORDINAL", "QUANTITY"
        ]:
            entity_text = ent.text.strip()
            if len(entity_text) > 1:
                entities.add(entity_text)
    
    return entities


def process_aalcr_dataset(
    csv_path: str,
    extracted_text_dir: str,
    output_dir: str = "./extracted_data/aalcr"
) -> None:
    """
    处理 AA-LCR 数据集：提取实体、chunks，并记录文档来源
    
    Args:
        csv_path: CSV 文件路径
        extracted_text_dir: 提取文本目录路径
        output_dir: 输出目录
    """
    print("=" * 80)
    print("开始处理 AA-LCR 数据集...")
    print("=" * 80)
    
    os.makedirs(output_dir, exist_ok=True)
    
    # 加载 spacy 模型
    print("\n正在加载 spacy 模型...")
    try:
        nlp = spacy.load("en_core_web_sm")
        print("✓ spacy 英文模型加载完成")
    except OSError:
        print("✗ 未找到 spacy 英文模型，请运行: python -m spacy download en_core_web_sm")
        raise
    
    # 加载问题
    print("\n正在加载问题数据...")
    questions = load_questions(csv_path)
    
    # 存储所有数据
    all_chunks = []
    all_entities = set()
    chunk_metadata = []  # 存储每个 chunk 的元数据
    question_data = []  # 存储问题数据
    
    # 按 document_set 分组处理
    document_sets = {}  # {document_set_key: [questions]}
    for q in questions:
        doc_category = q.get("document_category", "")
        doc_set_id = q.get("document_set_id", "")
        key = f"{doc_category}_{doc_set_id}"
        if key not in document_sets:
            document_sets[key] = []
        document_sets[key].append(q)
    
    print(f"\n发现 {len(document_sets)} 个不同的文档集")
    
    # 处理每个文档集
    for doc_set_key, doc_questions in document_sets.items():
        print(f"\n处理文档集: {doc_set_key} ({len(doc_questions)} 个问题)")
        
        # 获取第一个问题的文档信息（同一文档集的问题使用相同的文档）
        first_q = doc_questions[0]
        doc_category = first_q.get("document_category", "")
        doc_set_id = first_q.get("document_set_id", "")
        filenames = first_q.get("data_source_filenames", [])
        
        # 获取文档内容
        documents = get_document_set(extracted_text_dir, doc_category, doc_set_id, filenames)
        
        if not documents:
            print(f"⚠ 警告：文档集 {doc_set_key} 没有找到文档，跳过")
            continue
        
        print(f"  找到 {len(documents)} 个文档")
        
        # 处理每个文档（只对文章提取，不对问题提取）
        for filename, content in documents:
            # 提取 chunks（只从文章内容提取）
            chunks = extract_chunks_new_method(content, min_chunk_size=200)
            print(f"  文档 {filename}: 提取了 {len(chunks)} 个 chunks")
            
            # 提取实体（只从文章内容提取）
            doc_entities = extract_entities_with_spacy(content, nlp)
            all_entities.update(doc_entities)
            
            # 记录每个 chunk 的元数据，包含完整的来源信息
            for chunk_idx, chunk in enumerate(chunks):
                # 提取该chunk中的实体
                chunk_entities = extract_entities_with_spacy(chunk, nlp)
                
                chunk_metadata.append({
                    "chunk_id": len(all_chunks),
                    "source": {  # 来源信息
                        "document_category": doc_category,
                        "document_set_id": doc_set_id,
                        "filename": filename,
                        "document_set_key": doc_set_key,
                    },
                    "chunk_index": chunk_idx,
                    "chunk_length": len(chunk),
                    "entities": list(chunk_entities),  # 该chunk中的实体
                    "entity_count": len(chunk_entities)
                })
                all_chunks.append(chunk)
        
        # 保存问题数据
        for q in doc_questions:
            question_data.append({
                "question_id": q.get("question_id", ""),
                "question": q.get("question", ""),
                "answer": q.get("answer", []),
                "document_category": doc_category,
                "document_set_id": doc_set_id,
                "data_source_filenames": filenames,
                "data_source_urls": q.get("data_source_urls", "").split(";") if q.get("data_source_urls") else []
            })
    
    # 保存结果
    print("\n" + "=" * 80)
    print("保存处理结果...")
    print("=" * 80)
    
    # 保存 chunks
    chunks_file = os.path.join(output_dir, "aalcr_chunks.json")
    with open(chunks_file, 'w', encoding='utf-8') as f:
        json.dump(all_chunks, f, ensure_ascii=False, indent=2)
    print(f"✓ Chunks 已保存到: {chunks_file} (共 {len(all_chunks)} 个)")
    
    # 保存 chunk 元数据
    metadata_file = os.path.join(output_dir, "aalcr_chunk_metadata.json")
    with open(metadata_file, 'w', encoding='utf-8') as f:
        json.dump(chunk_metadata, f, ensure_ascii=False, indent=2)
    print(f"✓ Chunk 元数据已保存到: {metadata_file} (共 {len(chunk_metadata)} 条)")
    
    # 保存实体列表
    entities_file = os.path.join(output_dir, "aalcr_entities.txt")
    with open(entities_file, 'w', encoding='utf-8') as f:
        for entity in sorted(all_entities):
            f.write(f"{entity}\n")
    print(f"✓ 实体列表已保存到: {entities_file} (共 {len(all_entities)} 个实体)")
    
    # 保存问题数据
    questions_file = os.path.join(output_dir, "aalcr_questions.json")
    with open(questions_file, 'w', encoding='utf-8') as f:
        json.dump(question_data, f, ensure_ascii=False, indent=2)
    print(f"✓ 问题数据已保存到: {questions_file} (共 {len(question_data)} 个问题)")
    
    # 保存文档集信息（用于后续建树）
    document_sets_info = {}
    for doc_set_key, doc_questions in document_sets.items():
        first_q = doc_questions[0]
        document_sets_info[doc_set_key] = {
            "document_category": first_q.get("document_category", ""),
            "document_set_id": first_q.get("document_set_id", ""),
            "data_source_filenames": first_q.get("data_source_filenames", []),
            "question_count": len(doc_questions)
        }
    
    doc_sets_file = os.path.join(output_dir, "aalcr_document_sets.json")
    with open(doc_sets_file, 'w', encoding='utf-8') as f:
        json.dump(document_sets_info, f, ensure_ascii=False, indent=2)
    print(f"✓ 文档集信息已保存到: {doc_sets_file} (共 {len(document_sets_info)} 个文档集)")
    
    # 打印统计信息
    print("\n" + "=" * 80)
    print("处理完成！统计信息:")
    print("=" * 80)
    print(f"  - 总问题数: {len(question_data)}")
    print(f"  - 总文档集数: {len(document_sets_info)}")
    print(f"  - 总 chunks 数: {len(all_chunks)}")
    print(f"  - 总实体数: {len(all_entities)}")
    print(f"  - 平均每个文档集的 chunks 数: {len(all_chunks) / len(document_sets_info):.1f}")
    print(f"  - 平均每个文档集的实体数: {len(all_entities) / len(document_sets_info):.1f}")
    print("\n输出目录:", output_dir)


def main():
    import argparse
    
    parser = argparse.ArgumentParser(
        description="下载并处理 AA-LCR 数据集",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 下载并处理数据集（使用默认路径）
  python download_and_process_aalcr.py
  
  # 指定输出目录
  python download_and_process_aalcr.py --output-dir ./my_output
        """
    )
    
    parser.add_argument('--dataset-dir', type=str, default='./datasets/aalcr',
                       help='数据集下载目录（默认：./datasets/aalcr）')
    parser.add_argument('--output-dir', type=str, default='./extracted_data/aalcr',
                       help='处理结果输出目录（默认：./extracted_data/aalcr）')
    parser.add_argument('--skip-download', action='store_true',
                       help='跳过下载步骤（如果数据已存在）')
    
    args = parser.parse_args()
    
    # 下载数据集
    if not args.skip_download:
        csv_path, extracted_text_dir = download_aalcr_dataset(args.dataset_dir)
    else:
        csv_path = os.path.join(args.dataset_dir, "AA-LCR_Dataset.csv")
        # 尝试多个可能的解压目录名
        possible_dirs = [
            os.path.join(args.dataset_dir, "AA-LCR_extracted-text"),
            os.path.join(args.dataset_dir, "lcr", "lcr"),
            os.path.join(args.dataset_dir, "lcr"),
        ]
        extracted_text_dir = None
        for dir_path in possible_dirs:
            if os.path.exists(dir_path):
                extracted_text_dir = dir_path
                break
        
        if not os.path.exists(csv_path):
            print(f"✗ 错误：CSV 文件不存在: {csv_path}")
            sys.exit(1)
        
        if not extracted_text_dir:
            print(f"✗ 错误：找不到解压的文本目录，尝试过的路径: {possible_dirs}")
            print("提示：请确保已解压 AA-LCR_extracted-text.zip")
            sys.exit(1)
        
        print(f"✓ 找到文本目录: {extracted_text_dir}")
    
    # 处理数据集
    process_aalcr_dataset(csv_path, extracted_text_dir, args.output_dir)


if __name__ == "__main__":
    main()

