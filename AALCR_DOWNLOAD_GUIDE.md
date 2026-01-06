# AA-LCR 数据集手动下载指南

如果自动下载失败（网络问题），可以使用以下方法手动下载数据集。

## 方法1：使用 Hugging Face CLI（最简单，推荐）

```bash
# 1. 安装 Hugging Face CLI（如果还没安装）
curl -LsSf https://hf.co/cli/install.sh | bash

# 或者使用 pip 安装
pip install huggingface-cli

# 2. 下载数据集到指定目录
cd /Users/zongyikun/Downloads/CFT-RAG-2025-main
mkdir -p ./datasets/aalcr
hf download ArtificialAnalysis/AA-LCR --repo-type=dataset --local-dir=./datasets/aalcr
```

## 方法2：使用 Git Clone（适合需要版本控制）

```bash
cd /Users/zongyikun/Downloads/CFT-RAG-2025-main/datasets

# 克隆数据集仓库
git clone https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR

# 如果需要下载大文件（使用 Git LFS）
cd AA-LCR
git lfs install
git lfs pull

# 然后将文件移动到 aalcr 目录
cd ..
mv AA-LCR/* ../aalcr/ 2>/dev/null || true
```

## 方法3：从网页直接下载文件

1. **访问数据集页面**：
   - 打开浏览器，访问：https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR

2. **下载文件**：
   - 点击 "Files and versions" 标签
   - 找到并下载以下文件：
     - `AA-LCR_Dataset.csv` (约 145 KB)
     - `AA-LCR_extracted-text.zip` (文档文本压缩包)

3. **保存文件**：
   ```bash
   # 创建目录
   cd /Users/zongyikun/Downloads/CFT-RAG-2025-main
   mkdir -p ./datasets/aalcr
   
   # 将下载的文件移动到该目录
   # （假设文件下载到了 ~/Downloads 目录）
   mv ~/Downloads/AA-LCR_Dataset.csv ./datasets/aalcr/
   mv ~/Downloads/AA-LCR_extracted-text.zip ./datasets/aalcr/
   ```

4. **解压文件**：
   ```bash
   cd ./datasets/aalcr
   unzip AA-LCR_extracted-text.zip
   ```

## 方法4：使用 Python 脚本直接下载（使用 requests）

如果 Hugging Face CLI 不可用，可以使用以下 Python 脚本：

```python
import requests
import os
from pathlib import Path

def download_file(url, output_path):
    """下载文件"""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    response = requests.get(url, stream=True)
    response.raise_for_status()
    
    with open(output_path, 'wb') as f:
        for chunk in response.iter_content(chunk_size=8192):
            f.write(chunk)
    print(f"✓ 已下载: {output_path}")

# 下载 CSV 文件
csv_url = "https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR/resolve/main/AA-LCR_Dataset.csv"
csv_path = "./datasets/aalcr/AA-LCR_Dataset.csv"
download_file(csv_url, csv_path)

# 下载 ZIP 文件
zip_url = "https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR/resolve/main/AA-LCR_extracted-text.zip"
zip_path = "./datasets/aalcr/AA-LCR_extracted-text.zip"
download_file(zip_url, zip_path)

# 解压 ZIP 文件
import zipfile
with zipfile.ZipFile(zip_path, 'r') as zip_ref:
    zip_ref.extractall("./datasets/aalcr/")
print("✓ 已解压文件")
```

## 验证下载

下载完成后，检查文件是否存在：

```bash
cd /Users/zongyikun/Downloads/CFT-RAG-2025-main
ls -lh ./datasets/aalcr/
```

应该看到：
- `AA-LCR_Dataset.csv` (约 145 KB)
- `AA-LCR_extracted-text.zip`
- `AA-LCR_extracted-text/` 目录（解压后）

## 运行处理脚本

下载完成后，运行处理脚本：

```bash
source /Users/zongyikun/opt/anaconda3/bin/activate python310_arm
cd /Users/zongyikun/Downloads/CFT-RAG-2025-main
python download_and_process_aalcr.py --skip-download
```

## 文件结构

下载并解压后，目录结构应该是：

```
./datasets/aalcr/
├── AA-LCR_Dataset.csv
├── AA-LCR_extracted-text.zip
└── AA-LCR_extracted-text/
    ├── Academia/
    │   └── ac_markets/
    ├── Company_Documents/
    │   ├── co_dc_2023/
    │   └── co_dc_3023/
    ├── Government_Consultations/
    ├── Industry_Reports/
    ├── Legal/
    ├── Marketing/
    └── Survey_Reports/
```

## 常见问题

**Q: 下载速度很慢怎么办？**
A: 可以尝试使用代理或镜像站点，或者使用 Git LFS 下载。

**Q: 下载失败怎么办？**
A: 检查网络连接，或者尝试使用浏览器直接下载文件。

**Q: 如何验证文件完整性？**
A: 检查文件大小，CSV 文件应该约 145 KB，ZIP 文件大小会更大。

