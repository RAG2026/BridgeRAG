import os
import time
import tiktoken
from typing import Iterable

# 确保在导入OpenAI之前加载.env
from dotenv import load_dotenv
load_dotenv()

from lab_1806_vec_db import VecDB as RagVecDB
# RagMultiVecDB may not exist in this version, use RagVecDB for both
RagMultiVecDB = RagVecDB
from openai import OpenAI
import httpx

from rag_base.embed_model import get_embed_model
from trag_tree import EntityTree
from entity import ruler
from sentence_transformers import SentenceTransformer, util
import tiktoken

MAX_TOKENS = 16385

# 限制字符串长度
def truncate_to_fit(text, max_tokens, model_name):
    try:
        encoding = tiktoken.encoding_for_model(model_name)
    except (KeyError, Exception):
        # Fallback to cl100k_base for unknown models (like ge2.5-pro)
        try:
            encoding = tiktoken.get_encoding("cl100k_base")
        except Exception:
            # If tiktoken fails completely, use simple character-based estimation
            # Approximate: 1 token ≈ 4 characters for English, 1.5 for Chinese
            max_chars = max_tokens * 2  # Conservative estimate
            if len(text) <= max_chars:
                return text
            return text[:max_chars] + "..."
    
    tokens = encoding.encode(text)
    if len(tokens) > max_tokens:
        tokens = tokens[:max_tokens]
    return encoding.decode(tokens)


def get_model_name():
    return os.getenv("MODEL_NAME") or "ge2.5-pro"


# 对树节点上下文进行相关度排序
def rank_contexts(query: str, contexts: list, rank_k : int) -> list:
    # 如果contexts为空，直接返回空列表
    if not contexts or len(contexts) == 0:
        return []
    
    model = SentenceTransformer('all-MiniLM-L6-v2')  
    query_embedding = model.encode(query, convert_to_tensor=True)
    context_embeddings = model.encode(contexts, convert_to_tensor=True)
    
    # 如果context_embeddings为空或形状不正确，返回空列表
    if context_embeddings.shape[0] == 0:
        return []
    
    similarities = util.pytorch_cos_sim(query_embedding, context_embeddings)[0]
    
    top_indices = similarities.argsort(descending=True).tolist()
    ranked_contexts = []
    seen_embeddings = []
    
    for idx in top_indices:
        context = contexts[idx]
        context_embedding = context_embeddings[idx]
        
        # 计算与已选上下文的相似度，去除高度相似的项
        if any(util.pytorch_cos_sim(context_embedding, emb) > 0.9 for emb in seen_embeddings):
            continue
        
        ranked_contexts.append(context)
        seen_embeddings.append(context_embedding)
        
        if len(ranked_contexts) == rank_k:
            break
    
    return ranked_contexts


def enrich_results_with_summary_embeddings(results: list, db: RagVecDB | RagMultiVecDB, embed_model, query_embedding: list[float]):
    """
    For each raw_chunk result, find the corresponding tree_node and add its embedding as summary_embedding.
    Two chunks share one abstract (tree_node): chunk_id // 2 gives the pair_id.
    """
    enriched_results = []
    
    # Build maps: pair_id -> tree_node embedding, chunk_id -> chunk content
    tree_node_map = {}
    chunk_content_map = {}
    
    # First pass: collect tree_nodes and chunk contents from search results
    for r in results:
        if r.get("type") == "tree_node":
            pair_id = r.get("pair_id")
            if pair_id is not None:
                tree_text = r.get("content", r.get("title", ""))
                # Use the embedding from the result if available, otherwise compute it
                if "embedding" in r:
                    tree_node_map[pair_id] = r["embedding"]
                else:
                    tree_embedding = embed_model.encode([tree_text], normalize_embeddings=True)[0].tolist()
                    tree_node_map[pair_id] = tree_embedding
        
        elif r.get("type") == "raw_chunk":
            chunk_id = r.get("chunk_id")
            if chunk_id is not None:
                # Convert chunk_id to int for consistent key type
                try:
                    chunk_id_key = int(chunk_id) if isinstance(chunk_id, str) else chunk_id
                    chunk_content_map[chunk_id_key] = r.get("content", r.get("title", ""))
                except (ValueError, TypeError):
                    pass
    
    # Second pass: enrich raw_chunk results with summary_embeddings
    for r in results:
        if r.get("type") == "raw_chunk":
            chunk_id = r.get("chunk_id")
            if chunk_id is not None:
                # Calculate pair_id: two chunks share one abstract (chunk_id // 2)
                # Convert chunk_id to int if it's a string
                try:
                    chunk_id_int = int(chunk_id) if isinstance(chunk_id, str) else chunk_id
                    pair_id = chunk_id_int // 2
                except (ValueError, TypeError):
                    # If conversion fails, skip this result
                    continue
                
                if pair_id in tree_node_map:
                    # Use the existing tree_node embedding
                    r["summary_embedding"] = tree_node_map[pair_id]
                else:
                    # Build the tree_node text from the two chunks that share this abstract
                    chunk_ids_for_pair = [pair_id * 2, pair_id * 2 + 1]
                    merged_text_parts = []
                    for cid in chunk_ids_for_pair:
                        # Try both int and str keys for chunk_content_map
                        if cid in chunk_content_map:
                            merged_text_parts.append(chunk_content_map[cid])
                        elif str(cid) in chunk_content_map:
                            merged_text_parts.append(chunk_content_map[str(cid)])
                    
                    if merged_text_parts:
                        # Merge the two chunks to create the abstract text
                        merged_text = "\n".join(merged_text_parts)
                        # Compute embedding for the merged text (abstract)
                        r["summary_embedding"] = embed_model.encode([merged_text], normalize_embeddings=True)[0].tolist()
                    else:
                        # If we can't build the abstract, use the chunk's own embedding
                        r["summary_embedding"] = r.get("embedding")
                
                enriched_results.append(r)
        
        # For tree_node results, use their own embedding as summary_embedding
        elif r.get("type") == "tree_node":
            if "embedding" in r:
                r["summary_embedding"] = r["embedding"]
            else:
                tree_text = r.get("content", r.get("title", ""))
                r["summary_embedding"] = embed_model.encode([tree_text], normalize_embeddings=True)[0].tolist()
            enriched_results.append(r)
    
    return enriched_results


def filter_contexts_by_dual_threshold(
    results: list,
    query_embedding: list[float],
    threshold_chunk: float = 0.7,
    threshold_summary: float = 0.7,
):
    """
    Keep a chunk iff:
    1) sim(query, chunk) >= threshold_chunk
    2) sim(query, corresponding summary / tree node) >= threshold_summary

    Assumes each result dict contains:
      - "embedding": embedding of the raw chunk
      - "summary_embedding": embedding of the corresponding tree/summary node
    """
    filtered = []
    for r in results:
        # safety check
        if "embedding" not in r or "summary_embedding" not in r:
            continue

        sim_chunk = util.pytorch_cos_sim(
            util.tensor(query_embedding),
            util.tensor(r["embedding"])
        )[0].item()

        sim_summary = util.pytorch_cos_sim(
            util.tensor(query_embedding),
            util.tensor(r["summary_embedding"])
        )[0].item()

        if sim_chunk >= threshold_chunk and sim_summary >= threshold_summary:
            filtered.append(r)

    return filtered


retrieval_time = None
generation_time = None

def get_retrieval_time():
    """获取检索时间"""
    return retrieval_time

def get_generation_time():
    """获取生成时间"""
    return generation_time

def augment_prompt(query: str, db: RagVecDB | RagMultiVecDB, forest: list[EntityTree]=None, nlp=None, search_method=1, k=3, model_name="gpt-3.5-turbo", debug=False, max_hierarchy_depth=None):
    global retrieval_time
    
    embed_model = get_embed_model()
    
    start_time = time.time()
    input_embedding: list[float] = embed_model.encode([query])[0].tolist()
    
    # Get table_name from db - use module-level dict like build_index.py
    # First try to get from build_index's map (for newly created dbs)
    db_id = id(db)
    table_name = None
    
    # Check build_index module's map
    from rag_base import build_index
    if hasattr(build_index.build_index_on_chunks, '_db_table_map'):
        table_name = build_index.build_index_on_chunks._db_table_map.get(db_id)
    
    # Check load_vec_db module's map
    if table_name is None and hasattr(build_index.load_vec_db, '_db_table_map'):
        table_name = build_index.load_vec_db._db_table_map.get(db_id)
    
    # If still None, get from db directly
    if table_name is None:
        keys = db.get_all_keys()
        table_name = keys[0] if keys else "default_table"
        # Store in load_vec_db's map for future use
        if not hasattr(build_index.load_vec_db, '_db_table_map'):
            build_index.load_vec_db._db_table_map = {}
        build_index.load_vec_db._db_table_map[db_id] = table_name
    
    # 对于Cuckoo Filter (search_method=7)，跳过初始向量搜索，直接使用Cuckoo Filter逻辑
    if search_method == 7:
        # Cuckoo Filter不需要初始向量搜索，直接进入Cuckoo Filter逻辑
        results = []
    else:
        # VecDB.search requires (key, query, k, ...)
        search_results = db.search(table_name, input_embedding, k * 3)
        # Convert to expected format: list of dicts with "content", "title", "embedding", etc.
        results = []
        for metadata, distance in search_results:
            result = dict(metadata)  # Copy metadata
            result["distance"] = distance
            # Extract embedding if available, otherwise will compute in enrich function
            results.append(result)
    
    # Baseline RAG (search_method=0) 不需要abstract相关的处理
    if search_method == 0 or forest is None:
        # 对于baseline RAG，直接使用向量数据库检索的结果，只取top k
        results = results[:k]
        # 记录Baseline的检索时间（向量数据库检索完成到结果处理完成的时间）
        baseline_retrieval_end = time.time()
        retrieval_time = baseline_retrieval_end - start_time
    elif search_method == 7:
        # Cuckoo Filter (search_method=7): 新算法
        # 1. spaCy NLP实体识别 -> 2. Cuckoo Filter查询实体找到对应的abstract pair_ids
        # 3. 从abstract找到对应的chunks（每个abstract对应2个chunks: pair_id*2 和 pair_id*2+1）
        # 4. 计算query和所有chunks的余弦相似度，选top k（只计算chunk相似度，不算abstract相似度）
        # 检索时间从实体识别开始计算
        cuckoo_retrieval_start = time.time()
        results = []
        
        # 确保即使nlp为None也能执行fallback
        if nlp is not None:
            # Step 1: spaCy NLP实体识别
            # 重置entity_number，确保每次查询都重新计数
            from entity import ruler
            ruler.entity_number = 0
            
            query_lower = query.lower().strip()
            doc = nlp(query_lower)
            found_entities = []
            
            # 调试：检查所有识别的实体
            all_entities = [(ent.text, ent.label_) for ent in doc.ents]
            
            for ent in doc.ents:
                if ent.label_ == 'EXTRA':
                    found_entities.append(ent.text)
                    ruler.entity_number += 1  # 更新entity_number，与ruler模块保持一致
            
            # 调试：打印实体识别结果
            if debug:
                print(f"Debug [search_method=7]: query entity number: {ruler.entity_number}")
                if all_entities:
                    print(f"Debug [search_method=7]: All entities found: {all_entities}")
                if found_entities:
                    print(f"Debug [search_method=7]: Found EXTRA entities: {found_entities}")
                else:
                    print(f"Debug [search_method=7]: No EXTRA entities found. All entities: {all_entities}")
            
            # 改进：即使没有找到实体，也尝试回退到向量检索
            # 但如果有实体，优先使用Cuckoo Filter检索
            if found_entities:
                # 有实体，使用Cuckoo Filter检索
                # Step 2: 通过Cuckoo Filter找到实体对应的abstract pair_ids
                initial_pair_ids_set = set()  # 存储初始找到的pair_ids（实体直接匹配的）
                
                # 从Cuckoo Filter获取实体对应的abstract pair_ids
                from trag_tree import hash
                try:
                    from trag_tree.set_cuckoo_abstract_addresses import get_entity_abstract_addresses_from_cuckoo
                    use_new_api = True
                except ImportError:
                    use_new_api = False
                
                for entity_text in found_entities:
                    try:
                        if use_new_api:
                            # 新API：直接获取pair_ids列表
                            # 统一使用小写实体名称，确保与Cuckoo Filter中存储的一致
                            entity_text_lower = entity_text.lower()
                            pair_ids = get_entity_abstract_addresses_from_cuckoo(entity_text_lower)
                            if debug:
                                print(f"Debug [search_method=7]: Entity '{entity_text}' (lower: '{entity_text_lower}') -> Cuckoo Filter returned {len(pair_ids) if pair_ids else 0} pair_ids")
                            if pair_ids:
                                for pair_id in pair_ids:
                                    initial_pair_ids_set.add(pair_id)
                            else:
                                if debug:
                                    print(f"Debug [search_method=7]: Entity '{entity_text}' -> Cuckoo Filter returned empty pair_ids")
                        else:
                            # 旧API：从Cuckoo Filter提取（可能包含pair_id信息）
                            cuckoo_result = hash.cuckoo_extract(entity_text)
                            if debug:
                                print(f"Debug [search_method=7]: Entity '{entity_text}' -> Cuckoo Filter result: {cuckoo_result[:100] if cuckoo_result else 'None'}...")
                            if cuckoo_result:
                                # 解析pair_id（格式可能是 [Abstract pair_id=123]）
                                import re
                                pair_id_pattern = r'\[Abstract pair_id=(\d+)\]'
                                pair_ids = re.findall(pair_id_pattern, cuckoo_result)
                                if debug:
                                    print(f"Debug [search_method=7]: Entity '{entity_text}' -> Parsed {len(pair_ids)} pair_ids from cuckoo_result")
                                for pair_id_str in pair_ids:
                                    try:
                                        pair_id = int(pair_id_str)
                                        initial_pair_ids_set.add(pair_id)
                                    except ValueError:
                                        pass
                    except Exception as e:
                        if debug:
                            print(f"Warning: Failed to process entity '{entity_text}': {e}")
                        continue
                
                # Step 3: 根据max_hierarchy_depth回溯父子节点，扩展pair_ids
                # depth=1: 不追溯
                # depth=2: 向上追溯1层（父节点）+ 向下追溯1层（子节点）
                # depth=3: 向上追溯3层 + 向下追溯3层
                expanded_pair_ids = set(initial_pair_ids_set)
                if max_hierarchy_depth and max_hierarchy_depth > 1:
                    try:
                        import sys
                        current_module = sys.modules[__name__]
                        abstract_forest = getattr(current_module, '_abstract_forest', None)
                        
                        if abstract_forest:
                            for pair_id in initial_pair_ids_set:
                                for tree in abstract_forest:
                                    node = tree.find_node_by_pair_id(pair_id)
                                    if node:
                                        if max_hierarchy_depth == 2:
                                            # depth=2: 向上追溯1层（父节点）+ 向下追溯1层（子节点）
                                            # 向上追溯1层
                                            parent = node.get_parent()
                                            if parent:
                                                parent_pair_id = parent.get_pair_id()
                                                expanded_pair_ids.add(parent_pair_id)
                                                if debug:
                                                    print(f"Debug [search_method=7, depth=2]: Expanded pair_id {pair_id} -> added parent {parent_pair_id}")
                                            # 向下追溯1层
                                            children = node.get_children()
                                            for child in children:
                                                child_pair_id = child.get_pair_id()
                                                expanded_pair_ids.add(child_pair_id)
                                                if debug:
                                                    print(f"Debug [search_method=7, depth=2]: Expanded pair_id {pair_id} -> added child {child_pair_id}")
                                        elif max_hierarchy_depth == 3:
                                            # depth=3: 向上追溯3层 + 向下追溯3层
                                            # 向上追溯3层（父节点、祖父节点、曾祖父节点）
                                            ancestors = node.get_ancestors()
                                            for ancestor in ancestors[:3]:  # 最多取3层祖先
                                                ancestor_pair_id = ancestor.get_pair_id()
                                                expanded_pair_ids.add(ancestor_pair_id)
                                                if debug:
                                                    print(f"Debug [search_method=7, depth=3]: Expanded pair_id {pair_id} -> added ancestor {ancestor_pair_id}")
                                            
                                            # 向下追溯3层（递归，但限制深度）
                                            def add_descendants_with_depth(node, current_depth, max_depth):
                                                """递归添加后代节点，限制深度"""
                                                if current_depth >= max_depth:
                                                    return
                                                for child in node.get_children():
                                                    child_pair_id = child.get_pair_id()
                                                    expanded_pair_ids.add(child_pair_id)
                                                    if debug:
                                                        print(f"Debug [search_method=7, depth=3]: Expanded pair_id {pair_id} -> added descendant (depth={current_depth+1}) {child_pair_id}")
                                                    add_descendants_with_depth(child, current_depth + 1, max_depth)  # 递归添加子节点的子节点
                                            
                                            add_descendants_with_depth(node, 0, 3)  # 从当前节点开始，最多3层
                                        break
                            if debug:
                                print(f"Debug [search_method=7, depth={max_hierarchy_depth}]: Expanded from {len(initial_pair_ids_set)} to {len(expanded_pair_ids)} pair_ids")
                        else:
                            if debug:
                                print(f"Debug [search_method=7, depth={max_hierarchy_depth}]: AbstractForest not found, using initial_pair_ids only")
                    except Exception as e:
                        if debug:
                            print(f"Warning [search_method=7, depth={max_hierarchy_depth}]: Failed to expand pair_ids: {e}")
                        pass
                else:
                    # depth=1时不追溯，直接使用initial_pair_ids_set
                    if debug and max_hierarchy_depth is not None:
                        print(f"Debug [search_method=7, depth={max_hierarchy_depth}]: Not expanding (depth=1 or None)")
                
                # Step 4: 从扩展后的pair_ids获取所有相关的chunks
                # 注意：每个abstract对应5个chunks（不是2个），需要从向量数据库的metadata中读取chunk_ids
                all_chunk_ids = set()
                
                # 从向量数据库读取abstract metadata，获取每个abstract对应的chunk_ids
                from rag_base import build_index
                db_id = id(db)
                table_name = None
                if hasattr(build_index.load_vec_db, '_db_table_map'):
                    table_name = build_index.load_vec_db._db_table_map.get(db_id)
                if table_name is None:
                    keys = db.get_all_keys()
                    table_name = keys[0] if keys else "default_table"
                
                # 从向量数据库提取所有数据，找到abstract对应的chunk_ids
                # 同时缓存所有数据，供Step 5使用（避免重复读取）
                all_data = db.extract_data(table_name)
                pair_id_to_chunk_ids = {}  # 存储pair_id到chunk_ids的映射，供Step 6使用（需要在函数作用域内）
                cached_all_data = []  # 缓存所有数据
                
                for vec_data, metadata in all_data:
                    cached_all_data.append((vec_data, metadata))  # 缓存数据
                    result = dict(metadata)
                    if result.get("type") == "tree_node":
                        pair_id = result.get("pair_id")
                        if pair_id is not None:
                            # 从metadata中读取chunk_ids（可能是字符串格式的列表）
                            chunk_ids_str = result.get("chunk_ids", "")
                            chunk_ids = []
                            if chunk_ids_str:
                                try:
                                    import ast
                                    if isinstance(chunk_ids_str, str):
                                        if chunk_ids_str.startswith('['):
                                            chunk_ids = ast.literal_eval(chunk_ids_str)
                                        else:
                                            # 尝试按逗号分割
                                            chunk_ids = [int(x.strip()) for x in chunk_ids_str.split(',') if x.strip().isdigit()]
                                    elif isinstance(chunk_ids_str, list):
                                        chunk_ids = chunk_ids_str
                                except:
                                    pass
                            if chunk_ids:
                                pair_id_to_chunk_ids[pair_id] = chunk_ids
                
                # 将pair_id_to_chunk_ids存储到函数属性中，供Step 6使用
                if not hasattr(augment_prompt, '_pair_id_to_chunk_ids'):
                    augment_prompt._pair_id_to_chunk_ids = {}
                augment_prompt._pair_id_to_chunk_ids = pair_id_to_chunk_ids.copy()
                
                # 使用读取到的chunk_ids，如果没有则回退到旧的计算方式（兼容性）
                for pair_id in expanded_pair_ids:
                    if pair_id in pair_id_to_chunk_ids:
                        # 使用metadata中的chunk_ids（每个abstract对应5个chunks）
                        for chunk_id in pair_id_to_chunk_ids[pair_id]:
                            all_chunk_ids.add(chunk_id)
                    else:
                        # 回退：如果metadata中没有，使用旧的计算方式（兼容性，但应该不会发生）
                        # 旧逻辑：每个abstract对应2个chunks
                        chunk_id1 = pair_id * 2
                        chunk_id2 = pair_id * 2 + 1
                        all_chunk_ids.add(chunk_id1)
                        all_chunk_ids.add(chunk_id2)
                        if debug:
                            print(f"Warning [search_method=7]: pair_id {pair_id} not found in metadata, using fallback calculation (2 chunks per abstract)")
                
                # 调试：检查all_chunk_ids
                if debug:
                    print(f"Debug [search_method=7]: Initial pair_ids: {len(initial_pair_ids_set)}, Expanded pair_ids: {len(expanded_pair_ids)}, Total chunk_ids: {len(all_chunk_ids)}")
                
                # Step 5: 从向量数据库获取all_chunk_ids对应的chunks，直接计算query和所有chunks的余弦相似度，选top k
                if all_chunk_ids:
                    if debug:
                        print(f"Debug [search_method=7]: Executing extract_data() for {len(all_chunk_ids)} chunk_ids")
                    # 获取table_name
                    from rag_base import build_index
                    db_id = id(db)
                    table_name = None
                    if hasattr(build_index.load_vec_db, '_db_table_map'):
                        table_name = build_index.load_vec_db._db_table_map.get(db_id)
                    if table_name is None:
                        keys = db.get_all_keys()
                        table_name = keys[0] if keys else "default_table"
                    
                    # 从向量数据库提取数据，只处理all_chunk_ids中的chunks（候选池 = 这5m个chunks，每个abstract对应5个chunks）
                    # 注意：由于向量数据库API不支持直接通过chunk_id获取，需要遍历所有数据
                    # 但只处理chunk_id in all_chunk_ids的chunks，逻辑上就是直接获取这5m个chunks
                    # 使用之前缓存的数据，避免重复读取向量数据库
                    if cached_all_data:
                        all_data = cached_all_data
                    else:
                        all_data = db.extract_data(table_name)
                        cached_all_data = all_data  # 缓存数据
                    
                    candidate_chunks = []
                    found_chunk_ids = set()  # 跟踪已找到的chunks，用于提前停止优化
                    
                    for vec_data, metadata in all_data:
                        result = dict(metadata)
                        if result.get("type") == "raw_chunk":
                            chunk_id_str = result.get("chunk_id", "")
                            try:
                                chunk_id = int(chunk_id_str) if isinstance(chunk_id_str, str) else chunk_id_str
                                if chunk_id in all_chunk_ids:
                                    # 获取chunk的embedding（从向量数据或metadata）
                                    chunk_embedding = vec_data if vec_data else None
                                    if chunk_embedding is None:
                                        chunk_content = result.get("content", result.get("title", ""))
                                        if chunk_content:
                                            chunk_embedding = embed_model.encode([chunk_content], normalize_embeddings=True)[0].tolist()
                                    
                                    if chunk_embedding:
                                        # 直接计算query和chunk的余弦相似度（只计算chunk相似度，不算abstract相似度）
                                        from sentence_transformers import util
                                        similarity = util.pytorch_cos_sim(
                                            util.tensor(input_embedding),
                                            util.tensor(chunk_embedding)
                                        )[0].item()
                                        
                                        result["similarity"] = similarity
                                        result["embedding"] = chunk_embedding
                                        candidate_chunks.append(result)
                                        found_chunk_ids.add(chunk_id)
                                        
                                        # 优化：如果已找到所有需要的chunks，可以提前停止（但extract_data可能不支持，保留此逻辑以备将来优化）
                                        if len(found_chunk_ids) >= len(all_chunk_ids):
                                            if debug:
                                                print(f"Found all {len(all_chunk_ids)} chunks, early stopping")
                                            break
                            except (ValueError, TypeError) as e:
                                if debug:
                                    print(f"Warning: Failed to process chunk_id '{chunk_id_str}': {e}")
                                pass
                    
                    # Step 5: 按余弦相似度排序，选top k
                    if candidate_chunks:
                        # 去重（按chunk_id）
                        seen_chunk_ids = set()
                        unique_chunks = []
                        for chunk in candidate_chunks:
                            chunk_id_str = chunk.get("chunk_id", "")
                            try:
                                chunk_id = int(chunk_id_str) if isinstance(chunk_id_str, str) else chunk_id_str
                                if chunk_id not in seen_chunk_ids:
                                    seen_chunk_ids.add(chunk_id)
                                    unique_chunks.append(chunk)
                            except (ValueError, TypeError):
                                pass
                        
                        # 按相似度排序（降序）
                        unique_chunks.sort(key=lambda x: x.get("similarity", 0), reverse=True)
                        
                        # 改进：降低相似度阈值，不直接过滤掉低相似度的chunks
                        # 设置一个较低的阈值（0.1），只过滤掉完全不相关的chunks
                        min_similarity_threshold = 0.1
                        filtered_chunks = [chunk for chunk in unique_chunks if chunk.get("similarity", 0) >= min_similarity_threshold]
                        
                        # 如果过滤后还有足够的chunks，使用过滤后的；否则使用所有chunks
                        if len(filtered_chunks) >= k:
                            results = filtered_chunks[:k]
                        else:
                            # 如果过滤后chunks不足，使用所有chunks（即使相似度较低）
                            results = unique_chunks[:k]
                            if debug:
                                print(f"Debug [search_method=7]: Only {len(filtered_chunks)} chunks above threshold {min_similarity_threshold}, using top {len(results)} chunks (min similarity: {min(unique_chunks[:k], key=lambda x: x.get('similarity', 0)).get('similarity', 0):.4f})")
                        
                        # Step 6: 获取对应的abstracts内容（摘要）
                        # 从选中的chunks中提取对应的pair_ids，然后获取abstracts
                        # 注意：每个abstract对应5个chunks，需要从metadata中查找pair_id
                        selected_pair_ids = set()
                        # 使用之前构建的pair_id_to_chunk_ids映射来反向查找pair_id
                        # 从函数属性中获取pair_id_to_chunk_ids（在Step 4中构建）
                        pair_id_to_chunk_ids = getattr(augment_prompt, '_pair_id_to_chunk_ids', {})
                        for chunk in results:
                            chunk_id_str = chunk.get("chunk_id", "")
                            try:
                                chunk_id = int(chunk_id_str) if isinstance(chunk_id_str, str) else chunk_id_str
                                # 从pair_id_to_chunk_ids映射中查找包含此chunk_id的pair_id
                                found_pair_id = None
                                for pid, cids in pair_id_to_chunk_ids.items():
                                    if chunk_id in cids:
                                        found_pair_id = pid
                                        break
                                if found_pair_id is not None:
                                    selected_pair_ids.add(found_pair_id)
                                else:
                                    # 回退：如果metadata中没有，使用旧的计算方式（兼容性）
                                    # 旧逻辑：每个abstract对应2个chunks
                                    pair_id = chunk_id // 2
                                    selected_pair_ids.add(pair_id)
                                    if debug:
                                        print(f"Warning [search_method=7]: chunk_id {chunk_id} not found in metadata, using fallback pair_id={pair_id}")
                            except (ValueError, TypeError):
                                pass
                        
                        # 从向量数据库获取这些abstracts的内容
                        abstract_contents = []
                        if selected_pair_ids:
                            # 直接从向量数据库提取所有数据，然后筛选出selected_pair_ids对应的abstracts
                            all_data_abstracts = db.extract_data(table_name)
                            for vec_data, metadata in all_data_abstracts:
                                result = dict(metadata)
                                if result.get("type") == "tree_node":
                                    pair_id_str = result.get("pair_id", "")
                                    try:
                                        pair_id = int(pair_id_str) if isinstance(pair_id_str, str) else pair_id_str
                                        if pair_id in selected_pair_ids:
                                            abstract_content = result.get("content", result.get("title", ""))
                                            if abstract_content:
                                                abstract_contents.append(abstract_content)
                                    except (ValueError, TypeError):
                                        pass
                        
                        # 将abstracts内容存储到模块级变量，供后续构建prompt使用
                        if abstract_contents:
                            # 使用set去重，保持顺序
                            seen_abstracts = set()
                            unique_abstracts = []
                            for abs_content in abstract_contents:
                                if abs_content not in seen_abstracts:
                                    seen_abstracts.add(abs_content)
                                    unique_abstracts.append(abs_content)
                            # 将abstracts存储到results的metadata中，或者使用全局变量
                            # 我们将在构建prompt时使用这些abstracts
                            if not hasattr(augment_prompt, '_cuckoo_abstracts'):
                                augment_prompt._cuckoo_abstracts = []
                            augment_prompt._cuckoo_abstracts = unique_abstracts
                        else:
                            if hasattr(augment_prompt, '_cuckoo_abstracts'):
                                augment_prompt._cuckoo_abstracts = []
                else:
                    # 有实体但Cuckoo Filter没有找到对应的chunks，回退到向量检索
                    if debug:
                        print(f"Debug [search_method=7]: Found entities but no chunks retrieved, falling back to vector search")
            else:
                # 没有找到实体，直接回退到向量数据库检索
                if debug:
                    print(f"Debug [search_method=7]: No entities found, falling back to vector database search")
        
        # 如果没有通过实体找到chunks，回退到向量数据库检索
        # 改进：使用更宽松的检索策略（增加k值，不设置相似度阈值）
        if not results:
            if debug:
                print(f"Debug [search_method=7]: No chunks found via entity matching, falling back to vector database search")
            # 获取table_name
            from rag_base import build_index
            db_id = id(db)
            table_name = None
            if hasattr(build_index.load_vec_db, '_db_table_map'):
                table_name = build_index.load_vec_db._db_table_map.get(db_id)
            if table_name is None:
                keys = db.get_all_keys()
                table_name = keys[0] if keys else "default_table"
            
            # 改进的回退策略：使用更大的k值（k*5），优先检索raw_chunks，然后通过相似度排序选择top k
            # 这样可以找到更多候选，即使相似度不是很高
            try:
                # 使用更大的k值进行检索，获取更多候选
                fallback_k = max(k * 5, 20)  # 至少检索20个，或者k*5
                search_results = db.search(table_name, input_embedding, fallback_k)
                fallback_results = []
                
                # 优先处理raw_chunks，因为它们是英文原文
                raw_chunks = []
                tree_nodes = []
                
                for metadata, distance in search_results:
                    result = dict(metadata)
                    result["distance"] = distance
                    
                    # 改进：确保result有content字段，优先使用content，其次使用title
                    # 如果都没有，尝试从其他可能的字段获取
                    content = result.get("content", "").strip()
                    if not content:
                        content = result.get("title", "").strip()
                    if not content:
                        content = result.get("text", "").strip()
                    
                    if not content:
                        # 如果所有字段都为空，跳过这个结果
                        if debug:
                            print(f"Debug [search_method=7]: Skipping result with empty content, metadata keys: {list(result.keys())}")
                        continue
                    
                    result["content"] = content
                    
                    # 计算相似度（distance越小，相似度越高）
                    # 将distance转换为相似度
                    # 对于余弦距离，相似度 = 1 - distance（如果distance是0-2范围）
                    # 对于欧氏距离，使用1/(1+distance)作为相似度
                    if "distance" in result:
                        distance_val = abs(result["distance"])
                        # 假设distance是余弦距离（0-2范围），转换为相似度
                        if distance_val <= 2.0:
                            similarity = 1.0 - (distance_val / 2.0)
                        else:
                            # 如果是欧氏距离，使用1/(1+distance)
                            similarity = 1.0 / (1.0 + distance_val)
                        result["similarity"] = max(0.0, min(1.0, similarity))  # 限制在0-1范围
                    
                    # 按类型分类：优先raw_chunks
                    result_type = result.get("type", "")
                    if result_type == "raw_chunk":
                        raw_chunks.append(result)
                    elif result_type == "tree_node":
                        tree_nodes.append(result)
                    else:
                        # 未知类型，也添加到raw_chunks（可能是chunk）
                        raw_chunks.append(result)
                
                # 优先使用raw_chunks，如果不够再用tree_nodes
                if raw_chunks:
                    # 按相似度排序
                    raw_chunks.sort(key=lambda x: x.get("similarity", 0), reverse=True)
                    fallback_results = raw_chunks[:k]
                elif tree_nodes:
                    # 如果raw_chunks为空，使用tree_nodes
                    tree_nodes.sort(key=lambda x: x.get("similarity", 0), reverse=True)
                    fallback_results = tree_nodes[:k]
                
                # 确保至少有一些结果
                if fallback_results:
                    results = fallback_results
                    if debug:
                        print(f"Debug [search_method=7]: Fallback search returned {len(results)} results (from {fallback_k} candidates, {len(raw_chunks)} raw_chunks, {len(tree_nodes)} tree_nodes)")
                else:
                    if debug:
                        print(f"Debug [search_method=7]: Fallback search returned 0 results (from {fallback_k} candidates)")
                    results = []
                    
            except Exception as e:
                if debug:
                    print(f"Warning [search_method=7]: Fallback search failed: {e}")
                    import traceback
                    traceback.print_exc()
                results = []
        
        # 记录检索时间（从实体识别开始到检索完成的时间）
        cuckoo_retrieval_end = time.time()
        retrieval_time = cuckoo_retrieval_end - cuckoo_retrieval_start
    else:
        # Abstract RAG (其他search_method): Enrich results with summary_embeddings (two chunks share one abstract)
        results = enrich_results_with_summary_embeddings(results, db, embed_model, input_embedding)
        
        # Dual-similarity filtering: query–chunk AND query–summary
        # 保存过滤前的结果，以便在过滤后结果为空时回退
        results_before_filter = results.copy()
        results = filter_contexts_by_dual_threshold(
            results,
            input_embedding,
            threshold_chunk=0.6,
            threshold_summary=0.6,
        )
        
        # 如果过滤后结果为空，回退到未过滤的结果（但只取top k）
        # 这样可以避免因为阈值太严格导致完全没有检索内容
        if len(results) == 0:
            results = results_before_filter[:k]
        else:
            # Keep only top k results after filtering
            results = results[:k]
    end_time = time.time()
    if debug:
        execution_time = end_time - start_time
        # print(f"\n\033[1;31mVectorDB search time: {execution_time:.6f} seconds\033[0m\n")
        # print(f"Search with {k=}, {query=}; Got {len(results)} results")
        # for idx, r in enumerate(results):
        #     title = r["title"]
        #     print(f"{idx}: {title=}")

    # 构建source_knowledge，确保即使results为空也有内容
    # 改进：尝试多种方式获取content，包括检查所有可能的字段
    source_knowledge_parts = []
    for x in results:
        content = None
        # 尝试多种方式获取content
        if x.get("content") and x.get("content").strip():
            content = x.get("content")
        elif x.get("title") and x.get("title").strip():
            content = x.get("title")
        elif x.get("text") and x.get("text").strip():
            content = x.get("text")
        else:
            # 尝试从metadata的所有字段中查找最长的文本字段
            for key, value in x.items():
                if isinstance(value, str) and len(value.strip()) > 50:  # 至少50字符才认为是有效内容
                    content = value
                    break
        
        if content and content.strip():
            source_knowledge_parts.append(content)
    
    source_knowledge = "\n".join(source_knowledge_parts)
    
    # 如果source_knowledge为空，说明没有检索到任何内容，需要给出提示
    if not source_knowledge.strip():
        if debug:
            print(f"Warning: No content retrieved for query. Results count: {len(results)}")
            if results:
                print(f"  First result keys: {list(results[0].keys())}")
                print(f"  First result sample: {str(results[0])[:200]}")
        # 如果完全没有检索到内容，使用一个默认提示，而不是空字符串
        source_knowledge = "[No relevant information found in the knowledge base for this query. Please try rephrasing the question or check if the query contains relevant entities.]"
    
    # 对于Cuckoo Filter (search_method=7)，获取对应的abstracts（摘要）
    abstract_knowledge = ""
    if search_method == 7:
        # 获取之前存储的abstracts
        if hasattr(augment_prompt, '_cuckoo_abstracts') and augment_prompt._cuckoo_abstracts:
            abstract_knowledge = "\n---\n".join(augment_prompt._cuckoo_abstracts)
            # 清理，避免影响下一次调用
            augment_prompt._cuckoo_abstracts = []
        else:
            abstract_knowledge = ""

    if forest is None or search_method == 0:
        # max_allowed_tokens = MAX_TOKENS - 500
        # source_knowledge = truncate_to_fit(source_knowledge, max_allowed_tokens, model_name)
        # Baseline RAG: 使用简单的prompt
        if any(keyword in query.lower() for keyword in ['summarize', 'email', 'summary']):
            augmented_prompt = (
                f"Answer the question using the provided information.\n\nInformation:\n{source_knowledge}\n\nQuestion: \n{query}"
            )
        else:
            augmented_prompt = (
                f"Answer the question using the provided information.\n\nInformation:\n{source_knowledge}\n\nQuestion: \n{query}"
            )
        if debug:
            # print(f"augmented_prompt: {augmented_prompt}")
            pass
        return augmented_prompt

    node_list = []
    
    start_time = time.time()
    
    if search_method in [1, 2, 5, 6]:
        for entity_tree in forest:
            node_list += ruler.search_entity_info(entity_tree, nlp, query, search_method)
    elif search_method == 4:
        node_list = ruler.search_entity_info_naive_hash(nlp, query)
    elif search_method == 7:
        # Cuckoo Filter (search_method=7): 新算法已经在上面处理了chunks和abstracts
        # 这里不再需要额外的处理，直接使用之前获取的abstract_knowledge
        # 如果abstract_knowledge已经获取，就使用它；否则使用空字符串
        if abstract_knowledge:
            node_list = [abstract_knowledge]
        else:
            node_list = []
    elif search_method in [8, 9]:
        node_list = ruler.search_entity_info_ann(nlp, query)
    
    # print(f"\nlength of node_list: {len(node_list)}")    
    
    if search_method != 7:
        # For other search methods, node_list contains EntityNode objects
        node_list = [c.get_context() for c in node_list if c is not None]
    # For search_method == 7, node_list already contains strings from cuckoo filter

    print(f"query entity number: {ruler.entity_number}")

    node_list = rank_contexts(query, node_list, ruler.entity_number)
    
    tree_knowledge = "\n---\n".join(node_list)

    end_time = time.time()
    # tree_knowledge = tree_knowledge[:64000]
    
    max_allowed_tokens = (MAX_TOKENS - 500) // 2
    source_knowledge = truncate_to_fit(source_knowledge, max_allowed_tokens, model_name)
    tree_knowledge = truncate_to_fit(tree_knowledge, max_allowed_tokens, model_name)

    # max_allowed_tokens = (int)((MAX_TOKENS - 500) / 2)
    # source_knowledge = truncate_to_fit(source_knowledge, max_allowed_tokens, model_name)
    # tree_knowledge = truncate_to_fit(tree_knowledge, max_allowed_tokens, model_name)

    # Use English prompt for English queries (e.g., "Summarize the following email")
    # 对于Cuckoo Filter (search_method=7)，使用abstract_knowledge；对于其他方法，使用tree_knowledge
    if search_method == 7:
        # Cuckoo Filter: 使用abstract_knowledge（摘要）
        if abstract_knowledge:
            if any(keyword in query.lower() for keyword in ['summarize', 'email', 'summary']):
                augmented_prompt = (
                    f"Answer the question using the provided information.\n\nInformation:\n{source_knowledge}\n\nAbstracts:\n{abstract_knowledge}\n\nQuestion: \n{query}"
                )
            else:
                augmented_prompt = (
                    f"请回答问题，可以使用我提供的信息（不保证信息是有用的），在回答中不要有分析我提供信息的内容，直接说答案，答案要简略。\n\n信息:\n{source_knowledge}\n\n摘要：\n{abstract_knowledge}\n\n问题: \n{query}"
                )
        else:
            # 如果没有abstracts，只使用source_knowledge
            if any(keyword in query.lower() for keyword in ['summarize', 'email', 'summary']):
                augmented_prompt = (
                    f"Answer the question using the provided information.\n\nInformation:\n{source_knowledge}\n\nQuestion: \n{query}"
                )
            else:
                augmented_prompt = (
                    f"请回答问题，可以使用我提供的信息（不保证信息是有用的），在回答中不要有分析我提供信息的内容，直接说答案，答案要简略。\n\n信息:\n{source_knowledge}\n\n问题: \n{query}"
                )
    else:
        # 其他search_method: 使用tree_knowledge
        if any(keyword in query.lower() for keyword in ['summarize', 'email', 'summary']):
            augmented_prompt = (
                f"Answer the question using the provided information.\n\nInformation:\n{source_knowledge}\n\nRelations:\n{tree_knowledge}\n\nQuestion: \n{query}"
            )
        else:
            augmented_prompt = (
                f"请回答问题，可以使用我提供的信息（不保证信息是有用的），在回答中不要有分析我提供信息的内容，直接说答案，答案要简略。\n\n信息:\n{source_knowledge}\n\n关系：\n{tree_knowledge}\n\n问题: \n{query}"
            )

    execution_time = end_time - start_time
    retrieval_time = execution_time

    if debug:
        print(f"\n\033[1;31mEntity retrieval time: {execution_time:.6f} seconds\033[0m\n")
        # print(f"\n\nsource_knowledge: {source_knowledge}")
        # print(f"augmented_prompt: {augmented_prompt}")
    return augmented_prompt

# 使用API配置（优先使用环境变量，否则使用新的默认值）
api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("ARK_API_KEY") or "sk-busnzngzysfxwzlvyglfezgondkopwjmgqadfvtatrjeauvw"
# base_url应该是基础URL，不包含路径（OpenAI客户端会自动添加/v1/chat/completions）
base_url = os.environ.get("BASE_URL") or "https://sr-endpoint.horay.ai"

# 使用httpx.Timeout设置超时配置
timeout_config = httpx.Timeout(60.0, connect=20.0)  # 总超时60秒，连接超时20秒
client = OpenAI(
    api_key=api_key,
    base_url=base_url,
    timeout=timeout_config,
)

def rag_complete(
    prompt: str,
    db: RagVecDB | RagMultiVecDB,
    forest: list[EntityTree]=None,
    nlp=None,
    search_method=1,
    model_name: str | None = None,
    debug=False,
    max_hierarchy_depth=None,
) -> Iterable[str]:
    
    global retrieval_time
    global generation_time

    # 使用API配置（优先使用环境变量，否则使用新的默认值）
    # 注意：如果环境变量BASE_URL设置为旧的ARK URL，这里会覆盖它
    api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("ARK_API_KEY") or "sk-busnzngzysfxwzlvyglfezgondkopwjmgqadfvtatrjeauvw"
    # base_url应该是基础URL，不包含路径（OpenAI客户端会自动添加/v1/chat/completions）
    # 强制使用新的API地址，忽略环境变量中的旧配置
    base_url = os.environ.get("BASE_URL") or "https://sr-endpoint.horay.ai"
    # 如果环境变量设置了旧的ARK URL，强制使用新API
    if "ark.cn-beijing.volces.com" in base_url:
        print(f"[API配置] 检测到环境变量中的旧ARK URL，强制使用新API")
        base_url = "https://sr-endpoint.horay.ai"
    # 如果base_url包含/v1/chat/completions，需要移除（OpenAI客户端会自动添加）
    if "/v1/chat/completions" in base_url:
        base_url = base_url.replace("/v1/chat/completions", "").rstrip("/")
        print(f"[API配置] 移除了路径，base_url现在是: {base_url}")
    
    # 特殊处理：某些API可能需要完整路径，但OpenAI客户端会自动添加/v1/chat/completions
    # 如果API返回404，可能需要使用完整路径作为base_url
    # 这里我们先尝试标准格式，如果失败再使用完整路径

    # 使用httpx.Timeout设置超时配置
    timeout_config = httpx.Timeout(60.0, connect=20.0)  # 总超时60秒，连接超时20秒
    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=timeout_config,
    )

    # 模型名称：这是Gemini API（使用OpenAI兼容接口）
    # 从测试看，API接受 ge2.5-pro 作为模型名称（虽然响应中显示的是 google/gemini-2.5-pro）
    model_name = model_name or get_model_name() or "ge2.5-pro"

    start_time = time.time()

    # Check if using ARK API (base_url contains ark.cn-beijing.volces.com)
    # 新API (sr-endpoint.horay.ai) 使用标准OpenAI格式，不是ARK格式
    # 明确判断：只有ark.cn-beijing.volces.com才使用ARK格式，其他都使用标准OpenAI格式
    is_ark_api = "ark.cn-beijing.volces.com" in base_url
    
    # 调试：打印API配置（总是打印，方便排查问题）
    print(f"[API配置] base_url={base_url}, is_ark_api={is_ark_api}, model={model_name}")
    
    # 强制新API使用标准格式（如果base_url包含sr-endpoint.horay.ai，强制使用标准格式）
    if "sr-endpoint.horay.ai" in base_url:
        is_ark_api = False
        print(f"[API配置] 检测到sr-endpoint.horay.ai，强制使用标准OpenAI格式")
    
    if is_ark_api:
        # ARK API uses responses.create() with input format
        try:
            augmented_content = augment_prompt(prompt, db, forest, nlp, search_method=search_method, model_name=model_name, debug=debug, max_hierarchy_depth=max_hierarchy_depth)
            response = client.responses.create(
                model=model_name,
                input=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "input_text",
                                "text": augmented_content
                            }
                        ]
                    }
                ],
            )
            # ARK API returns complete response, not stream
            # ARK API response format: output is a list
            # [0] = ResponseReasoningItem (reasoning process)
            # [1] = ResponseOutputMessage (actual answer with content)
            text = ""
            if hasattr(response, 'output') and response.output:
                if isinstance(response.output, list):
                    # Look for ResponseOutputMessage (actual answer)
                    for item in response.output:
                        # Check if it's a message with content
                        if hasattr(item, 'content') and item.content:
                            if isinstance(item.content, list) and len(item.content) > 0:
                                content_item = item.content[0]
                                # Extract text from ResponseOutputText
                                if hasattr(content_item, 'text'):
                                    text = content_item.text
                                    break
                                elif isinstance(content_item, dict) and 'text' in content_item:
                                    text = content_item['text']
                                    break
                        # Fallback: check for text attribute directly
                        elif hasattr(item, 'text') and item.text:
                            text = item.text
                            break
            elif hasattr(response, 'choices') and response.choices:
                # Standard OpenAI format fallback
                text = response.choices[0].message.content if hasattr(response.choices[0].message, 'content') else str(response.choices[0])
            elif hasattr(response, 'content'):
                text = response.content
            
            # If still no text, try output_text attribute
            if not text and hasattr(response, 'output_text'):
                text = response.output_text
            
            # Last resort: convert to string
            if not text:
                text = str(response)
            
            # Yield text in chunks to maintain compatibility
            if text and len(text) > 0:
                chunk_size = 10
                for i in range(0, len(text), chunk_size):
                    yield text[i:i+chunk_size]
        except (AttributeError, Exception) as e:
            # Fallback to chat.completions if responses.create doesn't exist or other error
            print(f"[API回退] ARK API调用失败: {e}，回退到标准OpenAI格式")
            is_ark_api = False
    
    if not is_ark_api:
        # Standard OpenAI API format (Gemini API使用OpenAI兼容接口)
        # 先尝试stream模式，如果失败再尝试非stream模式
        try:
            # 尝试stream模式
            stream = client.chat.completions.create(
                model=model_name,
                messages=[
                    {
                        "role": "system",
                        "content": "You are a helpful assistant. You should use the same language as the user.",
                    },
                    {
                        "role": "user",
                        "content": augment_prompt(prompt, db, forest, nlp, search_method=search_method, model_name=model_name, debug=debug, max_hierarchy_depth=max_hierarchy_depth),
                    },
                ],
                stream=True,
            )
        except Exception as e:
            # 如果标准格式失败，尝试使用完整路径
            print(f"[API错误] 标准格式调用失败: {e}")
            print(f"[API调试] 尝试使用完整路径: {base_url}/v1/chat/completions")
            # 如果base_url不包含/v1/chat/completions，可能需要特殊处理
            # 404错误可能是因为API需要完整路径，但OpenAI客户端会自动添加/v1/chat/completions
            # 如果base_url是 https://sr-endpoint.horay.ai，客户端会请求 https://sr-endpoint.horay.ai/v1/chat/completions
            # 但如果API返回404，可能需要检查API地址是否正确
            # 尝试：使用完整路径作为base_url，但需要确保不会重复添加路径
            # 实际上，OpenAI客户端总是会添加/v1/chat/completions，所以如果base_url已经是完整路径，会导致重复
            # 解决方案：确保base_url不包含/v1/chat/completions，让客户端自动添加
            
            # 检查base_url是否包含路径
            if "/v1/chat/completions" in base_url:
                # 如果base_url已经包含路径，移除它
                base_url_clean = base_url.replace("/v1/chat/completions", "").rstrip("/")
                print(f"[API调试] base_url包含路径，清理为: {base_url_clean}")
            else:
                base_url_clean = base_url
            
            # 如果还是404，可能是API地址本身有问题，或者需要特殊配置
            # 让我们尝试直接使用完整路径，但需要自定义HTTP客户端来避免路径重复
            print(f"[API调试] 最终base_url: {base_url_clean}")
            print(f"[API调试] 客户端将请求: {base_url_clean}/v1/chat/completions")
            
            # 如果清理后的base_url和原来一样，说明问题不在路径
            # 可能是API密钥、模型名称或其他配置问题
            # 尝试使用非stream模式，因为curl测试显示API是工作的
            if base_url_clean == base_url:
                print(f"[API错误] base_url配置正确，但stream模式返回404，尝试使用非stream模式")
                try:
                    # 尝试非stream模式
                    response = client.chat.completions.create(
                        model=model_name,
                        messages=[
                            {
                                "role": "system",
                                "content": "You are a helpful assistant. You should use the same language as the user.",
                            },
                            {
                                "role": "user",
                                "content": augment_prompt(prompt, db, forest, nlp, search_method=search_method, model_name=model_name, debug=debug, max_hierarchy_depth=max_hierarchy_depth),
                            },
                        ],
                        stream=False,
                    )
                    # 将非stream响应转换为stream格式
                    text = response.choices[0].message.content
                    print(f"[API调试] 非stream模式成功，转换为stream格式")
                    # 模拟stream，分块yield
                    chunk_size = 10
                    for i in range(0, len(text), chunk_size):
                        yield text[i:i+chunk_size]
                    return  # 成功返回，不再继续
                except Exception as e2:
                    print(f"[API错误] 非stream模式也失败: {e2}")
                    print(f"[API回退] OpenAI客户端失败，尝试使用httpx直接调用API")
                    # 使用httpx直接调用API，绕过OpenAI客户端
                    # httpx已经在文件顶部导入，不需要再次导入
                    try:
                        import json
                        
                        augmented_content = augment_prompt(prompt, db, forest, nlp, search_method=search_method, model_name=model_name, debug=debug, max_hierarchy_depth=max_hierarchy_depth)
                        
                        api_url = f"{base_url}/v1/chat/completions"
                        headers = {
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                        }
                        payload = {
                            "model": model_name,
                            "messages": [
                                {
                                    "role": "system",
                                    "content": "You are a helpful assistant. You should use the same language as the user.",
                                },
                                {
                                    "role": "user",
                                    "content": augmented_content,
                                },
                            ],
                            "stream": True,
                        }
                        
                        print(f"[API调试] 使用httpx直接调用: {api_url}")
                        # 记录生成开始时间
                        generation_start_time = time.time()
                        
                        with httpx.Client(timeout=60.0) as http_client:
                            with http_client.stream(
                                "POST",
                                api_url,
                                headers=headers,
                                json=payload,
                            ) as response:
                                if response.status_code != 200:
                                    error_text = response.text
                                    raise Exception(f"HTTP {response.status_code}: {error_text}")
                                
                                # 处理stream响应
                                for line in response.iter_lines():
                                    if line:
                                        if line.startswith("data: "):
                                            data_str = line[6:]  # 移除 "data: " 前缀
                                            if data_str == "[DONE]":
                                                break
                                            try:
                                                data = json.loads(data_str)
                                                if "choices" in data and len(data["choices"]) > 0:
                                                    delta = data["choices"][0].get("delta", {})
                                                    content = delta.get("content", "")
                                                    if content:
                                                        yield content
                                            except json.JSONDecodeError:
                                                continue
                        
                        # 记录生成结束时间
                        generation_end_time = time.time()
                        global generation_time
                        generation_time = generation_end_time - generation_start_time
                        
                        print(f"[API调试] httpx直接调用成功，生成时间: {generation_time:.4f}秒")
                        # 注意：这里return后不会执行函数末尾的generation_time计算
                        # 但我们已经在这里计算了，所以没问题
                        return  # 成功返回
                    except Exception as e3:
                        print(f"[API错误] httpx直接调用也失败: {e3}")
                        print(f"[API错误] base_url配置正确，但API返回404，可能是API地址、密钥或模型名称问题")
                        raise e  # 抛出原始错误
            else:
                # 使用清理后的base_url重新创建客户端
                client_retry = OpenAI(
                    api_key=api_key,
                    base_url=base_url_clean,
                    timeout=timeout_config,
                )
                # 重新尝试调用
                stream = client_retry.chat.completions.create(
                    model=model_name,
                    messages=[
                        {
                            "role": "system",
                            "content": "You are a helpful assistant. You should use the same language as the user.",
                        },
                        {
                            "role": "user",
                            "content": augment_prompt(prompt, db, forest, nlp, search_method=search_method, model_name=model_name, debug=debug, max_hierarchy_depth=max_hierarchy_depth),
                        },
                    ],
                    stream=True,
                )
                print(f"[API调试] 使用清理后的base_url重试成功")
        for chunk in stream:
            choices = chunk.choices
            if len(choices) == 0:
                break
            content = choices[0].delta.content
            if content is not None:
                yield content

    end_time = time.time()

    generation_time = end_time - start_time

    # 只有当retrieval_time不为None时才计算Time Ratio
    if retrieval_time is not None and (retrieval_time + generation_time) > 0:
        print(f"\n\033[1;31mTime Ratio: {(retrieval_time*100.0)/(retrieval_time+generation_time):.6f}%\033[0m")
    else:
        print(f"\n\033[1;31mGeneration Time: {generation_time:.6f} seconds\033[0m")
