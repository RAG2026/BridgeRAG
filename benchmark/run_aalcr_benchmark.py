#!/usr/bin/env python
"""为AA-LCR数据集运行benchmark测试"""

import sys
import json
import os
import time
from pathlib import Path
from typing import List, Dict, Any

# 添加项目根目录到路径
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
from rag_base.build_index import load_vec_db
from rag_base.rag_complete import rag_complete
from trag_tree import build, hash

load_dotenv()


class AALCRBenchmarkRunner:
    """AA-LCR Benchmark测试运行器"""
    
    def __init__(self, vec_db_key: str = "aalcr", tree_num_max: int = 50, 
                 entities_file_name: str = "extracted_data/aalcr/aalcr_entities",
                 search_method: int = 7, node_num_max: int = 2000000,
                 max_hierarchy_depth: int = 1):
        self.vec_db_key = vec_db_key
        self.tree_num_max = tree_num_max
        self.entities_file_name = entities_file_name
        self.search_method = search_method
        self.node_num_max = node_num_max
        self.max_hierarchy_depth = max_hierarchy_depth
        
        print("=" * 80)
        print("初始化AA-LCR Benchmark Runner")
        print("=" * 80)
        print(f"  - vec_db_key: {vec_db_key}")
        print(f"  - search_method: {search_method} (Cuckoo Filter)")
        print(f"  - max_hierarchy_depth: {max_hierarchy_depth}")
        print(f"  - entities_file: {entities_file_name}")
        print()
        
        start_time = time.time()
        
        # 加载向量数据库
        vec_db_path = "./vec_db_cache/"
        self.vec_db = load_vec_db(vec_db_key, vec_db_path)
        print(f"✓ Vector DB加载完成 ({time.time() - start_time:.2f}秒)")
        
        # Cuckoo Filter (search_method == 7) - 不需要构建实体树，只需要加载实体列表和初始化spacy
        self.forest = None  # 不使用实体树
        
        # 从实体文件中读取所有实体
        entities_list = []
        entities_file_path_txt = f"{entities_file_name}.txt"
        
        if os.path.exists(entities_file_path_txt):
            with open(entities_file_path_txt, "r", encoding='utf-8') as f:
                for line in f:
                    entity = line.strip()
                    if entity:
                        entities_list.append(entity)
            print(f"✓ 从实体列表文件读取到 {len(entities_list)} 个实体: {entities_file_path_txt}")
        else:
            raise FileNotFoundError(f"实体文件不存在: {entities_file_path_txt}")
        
        # 初始化spacy（英文）
        from entity.ruler import enhance_spacy
        self.nlp = enhance_spacy(entities_list, language="en")
        print(f"✓ Spacy模型加载并增强完成（已添加 {len(entities_list)} 个实体模式）")
        
        # 初始化Cuckoo Filter
        if hash.filter is None:
            hash.change_filter(len(entities_list) * 2)  # 乘以2以留出空间
            print(f"✓ Cuckoo Filter已初始化，容量: {len(entities_list) * 2}")
        
        # 加载AbstractForest（优先从缓存加载，避免重新建树）
        # build_aalcr_trees.py已经构建好了AbstractForest并保存到缓存
        print("正在加载AbstractForest...")
        
        import pickle
        abstract_cache_dir = "./abstract_forest_cache"
        cache_file_path = f"{abstract_cache_dir}/abstract_forest_aalcr.pkl"
        
        # 检查缓存文件是否存在
        if not os.path.exists(cache_file_path):
            error_msg = f"""
错误：AbstractForest缓存文件不存在！

请先运行 build_aalcr_trees.py 构建AbstractForest：
    python build_aalcr_trees.py --max-abstracts-per-tree 1000 --model-name ep-20260102150801-7xrth

缓存文件路径: {cache_file_path}
"""
            print(error_msg)
            raise FileNotFoundError(f"AbstractForest缓存文件不存在: {cache_file_path}")
        
        # 从缓存加载
        print(f"发现缓存文件: {cache_file_path}")
        try:
            # 尝试使用不同的pickle协议加载
            cached_data = None
            for protocol in [None, 4, 3, 2]:
                try:
                    with open(cache_file_path, 'rb') as f:
                        if protocol is not None:
                            cached_data = pickle.load(f)
                        else:
                            # 默认协议
                            cached_data = pickle.load(f)
                        break
                except (EOFError, pickle.UnpicklingError) as e:
                    if protocol == 2:  # 最后一个协议也失败了
                        raise e
                    continue
            
            if cached_data is None:
                raise ValueError("所有pickle协议都加载失败")
            
            # 验证缓存有效性（检查实体数量是否匹配）
            cached_entities_count = cached_data.get('entities_count', 0)
            if cached_entities_count == len(entities_list):
                print(f"✓ 缓存有效（实体数量匹配: {cached_entities_count}）")
                self.abstract_forest = cached_data.get('abstract_forest', [])
                self.entity_to_abstract_map = cached_data.get('entity_to_abstract_map', {})
                self.entity_abstract_address_map = cached_data.get('entity_abstract_address_map', {})
                
                print(f"✓ 从缓存加载AbstractForest成功，包含 {len(self.abstract_forest)} 个AbstractTree")
                
                # 恢复Cuckoo Filter的映射（因为change_filter()会创建新实例）
                if self.entity_abstract_address_map:
                    print("正在恢复Cuckoo Filter地址映射...")
                    from trag_tree.set_cuckoo_abstract_addresses import set_entity_abstract_addresses_in_cuckoo
                    count = 0
                    for entity, abstract_nodes in self.entity_abstract_address_map.items():
                        if abstract_nodes:
                            # 如果abstract_nodes是AbstractNode对象，提取pair_ids
                            if hasattr(abstract_nodes[0], 'get_pair_id'):
                                pair_ids = [node.get_pair_id() for node in abstract_nodes]
                            elif isinstance(abstract_nodes[0], int):
                                pair_ids = abstract_nodes
                            else:
                                continue
                            if pair_ids:
                                set_entity_abstract_addresses_in_cuckoo(entity, pair_ids)
                                count += 1
                    print(f"✓ 已恢复 {count} 个entities的Abstract地址映射到Cuckoo Filter")
                
                print("✓ AbstractForest和Cuckoo Filter映射已就绪")
            else:
                error_msg = f"""
错误：缓存无效（实体数量不匹配）！

缓存中的实体数量: {cached_entities_count}
当前的实体数量: {len(entities_list)}

请重新运行 build_aalcr_trees.py 构建AbstractForest：
    python build_aalcr_trees.py --max-abstracts-per-tree 1000 --model-name ep-20260102150801-7xrth
"""
                print(error_msg)
                raise ValueError(f"缓存无效：实体数量不匹配（缓存={cached_entities_count}, 当前={len(entities_list)}）")
                
        except Exception as e:
            error_msg = f"""
错误：从缓存加载AbstractForest失败！

错误信息: {e}

请先运行 build_aalcr_trees.py 构建AbstractForest：
    python build_aalcr_trees.py --max-abstracts-per-tree 1000 --model-name ep-20260102150801-7xrth

缓存文件路径: {cache_file_path}
"""
            print(error_msg)
            import traceback
            traceback.print_exc()
            raise FileNotFoundError(f"无法加载AbstractForest缓存: {cache_file_path}")
        
        # 将abstract_forest存储到模块级变量，供augment_prompt使用
        import rag_base.rag_complete as rag_complete_module
        rag_complete_module._abstract_forest = self.abstract_forest
        
        print(f"✓ 初始化完成 ({time.time() - start_time:.2f}秒)")
        print()
    
    
    def run_benchmark(self, questions_file: str, output_file: str, 
                     max_samples: int = None, model_name: str = "ge2.5-pro"):
        """运行benchmark测试
        
        Args:
            questions_file: 问题文件路径（JSON格式）
            output_file: 输出结果文件路径
            max_samples: 最大测试样本数（None表示全部）
            model_name: LLM模型名称
        """
        print("=" * 80)
        print("开始运行AA-LCR Benchmark测试")
        print("=" * 80)
        print(f"  - 问题文件: {questions_file}")
        print(f"  - 输出文件: {output_file}")
        print(f"  - search_method: {self.search_method} (Cuckoo Filter)")
        print(f"  - max_hierarchy_depth: {self.max_hierarchy_depth}")
        print(f"  - 模型: {model_name}")
        print()
        
        # 加载问题数据
        with open(questions_file, 'r', encoding='utf-8') as f:
            questions = json.load(f)
        
        if max_samples:
            questions = questions[:max_samples]
        
        print(f"✓ 加载了 {len(questions)} 个问题")
        print()
        
        # 运行测试
        results = []
        total_start_time = time.time()
        
        for i, question_data in enumerate(questions, 1):
            question_id = question_data.get('question_id', str(i))
            question = question_data.get('question', '')
            reference_answer = question_data.get('answer', [])
            
            if isinstance(reference_answer, list):
                reference_answer = ' '.join(reference_answer)
            
            print(f"[{i}/{len(questions)}] 处理问题 {question_id}...")
            print(f"  问题: {question[:100]}...")
            
            # 记录时间
            query_start_time = time.time()
            
            try:
                # 调用RAG系统
                stream = rag_complete(
                    question,
                    self.vec_db,
                    self.forest,
                    self.nlp,
                    search_method=self.search_method,
                    model_name=model_name,
                    debug=True,  # 启用调试以检查fallback
                    max_hierarchy_depth=self.max_hierarchy_depth
                )
                
                # 收集响应
                response = ""
                for chunk in stream:
                    response += chunk
                
                query_end_time = time.time()
                query_time = query_end_time - query_start_time
                
                # 获取检索时间和生成时间
                from rag_base.rag_complete import get_retrieval_time, get_generation_time
                retrieval_time = get_retrieval_time() or 0
                generation_time = get_generation_time() or 0
                
                result = {
                    "question_id": question_id,
                    "question": question,
                    "reference_answer": reference_answer,
                    "prediction": response,
                    "total_time": query_time,
                    "retrieval_time": retrieval_time,
                    "generation_time": generation_time
                }
                
                results.append(result)
                
                print(f"  ✓ 完成 (总时间: {query_time:.2f}秒, 检索: {retrieval_time:.4f}秒, 生成: {generation_time:.2f}秒)")
                
            except Exception as e:
                print(f"  ✗ 错误: {e}")
                import traceback
                traceback.print_exc()
                results.append({
                    "question_id": question_id,
                    "question": question,
                    "reference_answer": reference_answer,
                    "prediction": "",
                    "error": str(e),
                    "total_time": 0,
                    "retrieval_time": 0,
                    "generation_time": 0
                })
            
            print()
        
        total_time = time.time() - total_start_time
        
        # 保存结果
        output_data = {
            "config": {
                "vec_db_key": self.vec_db_key,
                "search_method": self.search_method,
                "max_hierarchy_depth": self.max_hierarchy_depth,
                "model_name": model_name,
                "total_samples": len(questions),
                "total_time": total_time
            },
            "results": results
        }
        
        os.makedirs(os.path.dirname(output_file) if os.path.dirname(output_file) else '.', exist_ok=True)
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)
        
        print("=" * 80)
        print("Benchmark测试完成")
        print("=" * 80)
        print(f"  - 总样本数: {len(questions)}")
        print(f"  - 总时间: {total_time:.2f}秒")
        print(f"  - 平均时间: {total_time/len(questions):.2f}秒/样本")
        print(f"  - 结果已保存到: {output_file}")
        print()
        
        return output_file


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="运行AA-LCR数据集benchmark测试")
    parser.add_argument('--questions-file', type=str,
                       default='./extracted_data/aalcr/aalcr_questions.json',
                       help='问题文件路径')
    parser.add_argument('--vec-db-key', type=str, default='aalcr',
                       help='向量数据库key')
    parser.add_argument('--entities-file-name', type=str,
                       default='extracted_data/aalcr/aalcr_entities',
                       help='实体文件名（不含扩展名）')
    parser.add_argument('--search-method', type=int, default=7,
                       help='搜索方法（7=Cuckoo Filter）')
    parser.add_argument('--max-hierarchy-depth', type=int, default=1,
                       help='最大层次深度（1=不追溯，2=追溯1层，3=追溯3层）')
    parser.add_argument('--output', type=str,
                       default='./benchmark/results/aalcr_depth1.json',
                       help='输出结果文件路径')
    parser.add_argument('--max-samples', type=int, default=None,
                       help='最大测试样本数（None表示全部）')
    parser.add_argument('--model-name', type=str,
                       default='ge2.5-pro',
                       help='LLM模型名称（Gemini API使用ge2.5-pro）')
    
    args = parser.parse_args()
    
    # 创建runner
    runner = AALCRBenchmarkRunner(
        vec_db_key=args.vec_db_key,
        entities_file_name=args.entities_file_name,
        search_method=args.search_method,
        max_hierarchy_depth=args.max_hierarchy_depth
    )
    
    # 运行benchmark
    runner.run_benchmark(
        questions_file=args.questions_file,
        output_file=args.output,
        max_samples=args.max_samples,
        model_name=args.model_name
    )


if __name__ == "__main__":
    main()

