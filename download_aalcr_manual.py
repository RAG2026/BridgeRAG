#!/usr/bin/env python
"""
手动下载 AA-LCR 数据集的简单脚本
使用 requests 直接下载文件
"""

import os
import requests
import zipfile
from pathlib import Path

def download_file(url, output_path, chunk_size=8192):
    """下载文件并显示进度"""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    print(f"正在下载: {os.path.basename(output_path)}...")
    response = requests.get(url, stream=True, timeout=300)
    response.raise_for_status()
    
    total_size = int(response.headers.get('content-length', 0))
    downloaded = 0
    
    with open(output_path, 'wb') as f:
        for chunk in response.iter_content(chunk_size=chunk_size):
            if chunk:
                f.write(chunk)
                downloaded += len(chunk)
                if total_size > 0:
                    percent = (downloaded / total_size) * 100
                    print(f"\r  进度: {percent:.1f}% ({downloaded}/{total_size} bytes)", end='', flush=True)
    
    print(f"\n✓ 已下载: {output_path} ({downloaded} bytes)")

def main():
    base_dir = Path(__file__).parent
    output_dir = base_dir / "datasets" / "aalcr"
    output_dir.mkdir(parents=True, exist_ok=True)
    
    print("=" * 80)
    print("手动下载 AA-LCR 数据集")
    print("=" * 80)
    
    # 文件 URL
    base_url = "https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR/resolve/main"
    
    files = {
        "AA-LCR_Dataset.csv": f"{base_url}/AA-LCR_Dataset.csv",
        "AA-LCR_extracted-text.zip": f"{base_url}/extracted_text/AA-LCR_extracted-text.zip"
    }
    
    # 下载文件
    for filename, url in files.items():
        output_path = output_dir / filename
        
        if output_path.exists():
            print(f"✓ 文件已存在，跳过: {filename}")
            continue
        
        try:
            download_file(url, str(output_path))
        except Exception as e:
            print(f"✗ 下载失败: {e}")
            print(f"  请手动访问以下链接下载:")
            print(f"  {url}")
            return
    
    # 解压 ZIP 文件
    zip_path = output_dir / "AA-LCR_extracted-text.zip"
    extracted_dir = output_dir / "AA-LCR_extracted-text"
    
    if zip_path.exists() and not extracted_dir.exists():
        print("\n正在解压文件...")
        try:
            with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                zip_ref.extractall(output_dir)
            print(f"✓ 已解压到: {extracted_dir}")
        except Exception as e:
            print(f"✗ 解压失败: {e}")
            return
    
    print("\n" + "=" * 80)
    print("下载完成！")
    print("=" * 80)
    print(f"文件保存在: {output_dir}")
    print("\n现在可以运行处理脚本:")
    print("  python download_and_process_aalcr.py --skip-download")

if __name__ == "__main__":
    try:
        import requests
    except ImportError:
        print("需要安装 requests: pip install requests")
        exit(1)
    
    main()

