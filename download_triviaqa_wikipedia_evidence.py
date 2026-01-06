#!/usr/bin/env python3
"""
重新下载TriviaQA数据集的Wikipedia Evidence文档

从官方链接下载完整的wikipedia证据文件
"""

import os
import json
import requests
import tarfile
from pathlib import Path
from tqdm import tqdm

def download_triviaqa_rc(output_dir="./datasets/raw/triviaqa_official"):
    """从官方链接下载TriviaQA RC数据集"""
    os.makedirs(output_dir, exist_ok=True)
    
    print("=" * 80)
    print("从官方链接下载TriviaQA RC数据集（包含Wikipedia证据）")
    print("=" * 80)
    print()
    
    # 官方下载链接
    url = "http://nlp.cs.washington.edu/triviaqa/data/triviaqa-rc.tar.gz"
    filename = "triviaqa-rc.tar.gz"
    filepath = os.path.join(output_dir, filename)
    
    # 检查文件是否已存在且完整（至少2GB）
    if os.path.exists(filepath):
        file_size = os.path.getsize(filepath) / (1024 * 1024 * 1024)  # GB
        if file_size < 2.0:  # 小于2GB认为不完整
            print(f"⚠️  文件已存在但不完整: {filepath} ({file_size:.2f}GB，应约为2.5GB)")
            print("删除不完整文件，重新下载...")
            os.remove(filepath)
        else:
            print(f"✓ 文件已存在: {filepath} ({file_size:.2f}GB)")
            print("使用现有文件...")
            return filepath
    
    print(f"正在下载: {url}")
    print(f"保存到: {filepath}")
    print("这可能需要一些时间（约2.5GB），请耐心等待...")
    print()
    
    try:
        response = requests.get(url, stream=True, timeout=300)
        response.raise_for_status()
        
        total_size = int(response.headers.get('content-length', 0))
        
        with open(filepath, 'wb') as f:
            with tqdm(total=total_size, unit='B', unit_scale=True, unit_divisor=1024, desc="下载") as pbar:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        pbar.update(len(chunk))
        
        print(f"\n✓ 下载完成: {filepath}")
        return filepath
        
    except Exception as e:
        print(f"✗ 下载失败: {e}")
        import traceback
        traceback.print_exc()
        return None

def extract_wikipedia_evidence(tar_file, output_dir="./datasets/raw/triviaqa_official"):
    """从tar.gz文件中提取Wikipedia证据文件"""
    print("=" * 80)
    print("提取Wikipedia证据文件")
    print("=" * 80)
    print()
    
    wikipedia_dir = os.path.join(output_dir, "evidence", "wikipedia")
    os.makedirs(wikipedia_dir, exist_ok=True)
    
    # 统计信息
    extracted_count = 0
    skipped_count = 0
    
    try:
        with tarfile.open(tar_file, 'r:gz') as tar:
            # 获取所有成员
            members = tar.getmembers()
            
            # 筛选出wikipedia目录下的.txt文件
            wikipedia_files = [
                member for member in members 
                if 'evidence/wikipedia' in member.name and member.name.endswith('.txt')
            ]
            
            print(f"找到 {len(wikipedia_files)} 个Wikipedia证据文件")
            print(f"提取到: {wikipedia_dir}")
            print()
            
            # 提取文件
            for member in tqdm(wikipedia_files, desc="提取文件"):
                try:
                    # 获取文件名（去除路径前缀）
                    filename = os.path.basename(member.name)
                    output_path = os.path.join(wikipedia_dir, filename)
                    
                    # 如果文件已存在，询问是否覆盖
                    if os.path.exists(output_path):
                        skipped_count += 1
                        continue
                    
                    # 提取文件
                    tar.extract(member, path=output_dir)
                    
                    # 移动文件到正确位置（如果提取到了子目录）
                    extracted_path = os.path.join(output_dir, member.name)
                    if os.path.exists(extracted_path) and extracted_path != output_path:
                        # 确保目标目录存在
                        os.makedirs(os.path.dirname(output_path), exist_ok=True)
                        os.rename(extracted_path, output_path)
                    
                    extracted_count += 1
                    
                except Exception as e:
                    print(f"\n⚠️  提取文件 {member.name} 时出错: {e}")
                    continue
        
        print(f"\n✓ 提取完成:")
        print(f"  - 新提取文件: {extracted_count}")
        print(f"  - 跳过文件（已存在）: {skipped_count}")
        print(f"  - 总文件数: {extracted_count + skipped_count}")
        print(f"  - 输出目录: {wikipedia_dir}")
        
        return wikipedia_dir
        
    except Exception as e:
        print(f"✗ 提取失败: {e}")
        import traceback
        traceback.print_exc()
        return None

def extract_all_evidence_structure(tar_file, output_dir="./datasets/raw/triviaqa_official"):
    """提取完整的evidence目录结构（包括wikipedia和web）"""
    print("=" * 80)
    print("提取完整的Evidence目录结构")
    print("=" * 80)
    print()
    
    try:
        with tarfile.open(tar_file, 'r:gz') as tar:
            # 提取所有evidence目录下的文件
            evidence_members = [
                member for member in tar.getmembers()
                if 'evidence/' in member.name
            ]
            
            print(f"找到 {len(evidence_members)} 个evidence文件")
            print(f"提取到: {output_dir}")
            print()
            
            # 提取文件
            for member in tqdm(evidence_members, desc="提取文件"):
                try:
                    tar.extract(member, path=output_dir)
                except Exception as e:
                    print(f"\n⚠️  提取文件 {member.name} 时出错: {e}")
                    continue
        
        # 统计提取的文件
        wikipedia_dir = os.path.join(output_dir, "evidence", "wikipedia")
        web_dir = os.path.join(output_dir, "evidence", "web")
        
        wikipedia_count = len([f for f in os.listdir(wikipedia_dir) if f.endswith('.txt')]) if os.path.exists(wikipedia_dir) else 0
        web_count = len([f for f in os.listdir(web_dir) if f.endswith('.txt')]) if os.path.exists(web_dir) else 0
        
        print(f"\n✓ 提取完成:")
        print(f"  - Wikipedia文件: {wikipedia_count}")
        print(f"  - Web文件: {web_count}")
        print(f"  - 输出目录: {output_dir}/evidence/")
        
        return wikipedia_dir
        
    except Exception as e:
        print(f"✗ 提取失败: {e}")
        import traceback
        traceback.print_exc()
        return None

def main():
    """主函数"""
    import argparse
    
    parser = argparse.ArgumentParser(description="重新下载TriviaQA Wikipedia证据文件")
    parser.add_argument('--output-dir', type=str, default='./datasets/raw/triviaqa_official',
                       help='输出目录')
    parser.add_argument('--skip-download', action='store_true',
                       help='跳过下载，直接使用现有的tar.gz文件')
    parser.add_argument('--only-wikipedia', action='store_true',
                       help='只提取wikipedia文件（不提取web文件）')
    
    args = parser.parse_args()
    
    print("=" * 80)
    print("重新下载TriviaQA Wikipedia证据文件")
    print("=" * 80)
    print()
    
    tar_file = os.path.join(args.output_dir, "triviaqa-rc.tar.gz")
    
    # 1. 下载tar.gz文件
    if not args.skip_download:
        downloaded_file = download_triviaqa_rc(args.output_dir)
        if not downloaded_file:
            print("\n✗ 下载失败，退出")
            return
        tar_file = downloaded_file
    else:
        if not os.path.exists(tar_file):
            print(f"✗ 文件不存在: {tar_file}")
            print("请先下载文件，或移除--skip-download选项")
            return
        print(f"使用现有文件: {tar_file}")
    
    print()
    
    # 2. 提取文件
    if args.only_wikipedia:
        wikipedia_dir = extract_wikipedia_evidence(tar_file, args.output_dir)
    else:
        wikipedia_dir = extract_all_evidence_structure(tar_file, args.output_dir)
    
    if wikipedia_dir:
        # 统计最终文件数
        if os.path.exists(wikipedia_dir):
            file_count = len([f for f in os.listdir(wikipedia_dir) if f.endswith('.txt')])
            print(f"\n✓ 最终Wikipedia文件数: {file_count}")
            
            # 显示一些示例文件名
            sample_files = [f for f in os.listdir(wikipedia_dir) if f.endswith('.txt')][:5]
            print(f"\n示例文件:")
            for f in sample_files:
                print(f"  - {f}")
        
        print("\n" + "=" * 80)
        print("✓ 所有步骤完成！")
        print("=" * 80)
        print(f"\nWikipedia证据文件位置: {wikipedia_dir}")
        print("\n下一步:")
        print("  1. 使用这些文件构建向量数据库")
        print("  2. 构建AbstractForest")
    else:
        print("\n✗ 提取失败")

if __name__ == "__main__":
    main()

