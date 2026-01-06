#!/bin/bash
echo "正在安装Git LFS..."
if command -v brew &> /dev/null; then
    brew install git-lfs
    git lfs install
    echo "✅ Git LFS安装完成"
else
    echo "⚠️ 未找到Homebrew，请手动安装Git LFS:"
    echo "   brew install git-lfs"
    echo "   git lfs install"
fi
