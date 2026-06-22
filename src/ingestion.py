import os
import json
import pickle
import hashlib
import math
from typing import List, Union
from pathlib import Path
from tqdm import tqdm

from dotenv import load_dotenv
from openai import OpenAI
from rank_bm25 import BM25Okapi
import faiss
import numpy as np
from tenacity import retry, wait_fixed, stop_after_attempt
import dashscope
from dashscope import TextEmbedding


# BM25Ingestor：BM25索引构建与保存工具
class BM25Ingestor:
    def __init__(self):
        pass

    def create_bm25_index(self, chunks: List[str]) -> BM25Okapi:
        """从文本块列表创建BM25索引"""
        tokenized_chunks = [chunk.split() for chunk in chunks]
        return BM25Okapi(tokenized_chunks)
    
    def process_reports(self, all_reports_dir: Path, output_dir: Path):
        """
        批量处理所有报告，生成并保存BM25索引。
        参数：
            all_reports_dir (Path): 存放JSON报告的目录
            output_dir (Path): 保存BM25索引的目录
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        all_report_paths = list(all_reports_dir.glob("*.json"))

        for report_path in tqdm(all_report_paths, desc="Processing reports for BM25"):
            # 加载报告
            with open(report_path, 'r', encoding='utf-8') as f:
                report_data = json.load(f)
                
            # 提取文本块并创建BM25索引
            text_chunks = [chunk['text'] for chunk in report_data['content']['chunks']]
            bm25_index = self.create_bm25_index(text_chunks)
            
            # 保存BM25索引，文件名用sha1_name
            sha1_name = report_data["metainfo"]["sha1_name"]
            output_file = output_dir / f"{sha1_name}.pkl"
            with open(output_file, 'wb') as f:
                pickle.dump(bm25_index, f)
                
        print(f"Processed {len(all_report_paths)} reports")

# VectorDBIngestor：向量库构建与保存工具
class VectorDBIngestor:
    def __init__(self):
        # 初始化DashScope API Key: 先load_dotenv再拿key
        load_dotenv()  
        dashscope.api_key = os.getenv("DASHSCOPE_API_KEY") or ""

    @retry(wait=wait_fixed(10), stop=stop_after_attempt(5))
    def _get_embeddings(self, text: Union[str, List[str]], model: str = "text-embedding-v4") -> List[float]:
        # 获取文本或文本块的嵌入向量，支持重试（使用阿里云DashScope，分批处理）
        if isinstance(text, str) and not text.strip():
            raise ValueError("Input text cannot be an empty string.")
        
        # 保证 input 为一维字符串列表或单个字符串
        if isinstance(text, list):
            text_chunks = text
        else:
            text_chunks = [text]

        # 类型检查，确保每一项都是字符串
        if not all(isinstance(x, str) for x in text_chunks):
            raise ValueError("所有待嵌入文本必须为字符串类型！实际类型: {}".format([type(x) for x in text_chunks]))

        # 过滤空字符串
        text_chunks = [x for x in text_chunks if x.strip()]
        if not text_chunks:
            raise ValueError("所有待嵌入文本均为空字符串！")
        # print('start embedding ================================')
        embeddings = []
        MAX_BATCH_SIZE = 6
        LOG_FILE = 'embedding_error.log'
        total_batches = math.ceil(len(text_chunks) / MAX_BATCH_SIZE)
        for i in tqdm(range(0, len(text_chunks), MAX_BATCH_SIZE), desc=f"Embedding batches (total {total_batches})", leave=False):
            batch = text_chunks[i:i+MAX_BATCH_SIZE]
            resp = TextEmbedding.call(
                model="text-embedding-v4",
                input=batch
            )
            # 修复 Terminal#716-1038: 网络偶发返回 None
            if resp is None:
                raise RuntimeError(f"DashScope API 返回 None，重试中 batch={i//MAX_BATCH_SIZE+1}/{total_batches}")
            if hasattr(resp, 'status_code') and resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}: {str(resp)[:200]}")
            # print('i=',i)
            # print('resp=',resp)
            # with open(LOG_FILE, 'a', encoding='utf-8') as f:
            #     f.write('i='+str(i)+'\n')
            #     f.write('resp='+str(resp)+'\n')
            # 兼容单条和多条输入
            if 'output' in resp and 'embeddings' in resp['output']:
                # print('11111111')
                for emb in resp['output']['embeddings']:
                    if emb['embedding'] is None or len(emb['embedding']) == 0:
                        error_text = batch[emb.text_index] if hasattr(emb, 'text_index') else None
                        with open(LOG_FILE, 'a', encoding='utf-8') as f:
                            f.write(f"DashScope返回的embedding为空，text_index={getattr(emb, 'text_index', None)}，文本内容如下：\n{error_text}\n{'-'*60}\n")
                        raise RuntimeError(f"DashScope返回的embedding为空，text_index={getattr(emb, 'text_index', None)}，文本内容已写入 {LOG_FILE}")
                    embeddings.append(emb['embedding'])
            elif 'output' in resp and 'embedding' in resp['output']:
                if resp['output']['embedding'] is None or len(resp['output']['embedding']) == 0:
                    # print('22222222')
                    with open(LOG_FILE, 'a', encoding='utf-8') as f:
                        f.write("DashScope返回的embedding为空，文本内容如下：\n{}\n{}\n".format(batch[0] if batch else None, '-'*60))
                    raise RuntimeError("DashScope返回的embedding为空，文本内容已写入 {}".format(LOG_FILE))
                embeddings.append(resp.output.embedding)
            else:
                # print('33333333')
                raise RuntimeError(f"DashScope embedding API返回格式异常: {resp}")
        return embeddings

    def _create_vector_db(self, embeddings: List[float]):
        # 用faiss构建向量库，采用内积（余弦距离）
        # 注意：只打印长度/维度等统计数字，不要输出向量数组本身内容
        #       使用 tqdm.write 避免与内嵌 tqdm 进度条输出乱序
        tqdm.write(f"  [faiss进度] 待处理向量数: {len(embeddings)} 个")
        embeddings_array = np.array(embeddings, dtype=np.float32)
        dimension = len(embeddings[0])
        tqdm.write(f"  [faiss进度] 向量维度: {dimension} 维")
        index = faiss.IndexFlatIP(dimension)  # Cosine distance
        tqdm.write(f"  [faiss进度] 索引构建中...")
        index.add(embeddings_array)
        tqdm.write(f"  [faiss进度] 完成! 索引ntotal={index.ntotal}")
        return index
    
    def _process_report(self, report: dict):
        # 针对单份报告，提取文本块并生成向量库
        text_chunks = [chunk['text'] for chunk in report['content']['chunks']]
        embeddings = self._get_embeddings(text_chunks)
        index = self._create_vector_db(embeddings)
        return index

    def process_reports(self, all_reports_dir: Path, output_dir: Path):
        # 批量处理所有报告，生成并保存faiss向量库
        all_report_paths = list(all_reports_dir.glob("*.json"))
        output_dir.mkdir(parents=True, exist_ok=True)

        # =========增量检测：已有同名 .faiss 文件则跳过=========
        done_names = set([f.stem for f in output_dir.glob('*.faiss')])
        todo_paths = []
        for p in all_report_paths:
            with open(p, 'r', encoding='utf-8') as file:
                nm = json.load(file)["metainfo"]["sha1_name"]
            if nm not in done_names:
                todo_paths.append((p, nm))
        # =========================================================

        skip_cnt = len(all_report_paths) - len(todo_paths)
        if skip_cnt > 0:
            print(f"  [info] vector_dbs 检测已有 {skip_cnt} 个向量库,跳过不重新生成！")

        for report_path, sha1_name in tqdm(todo_paths, desc="Processing reports"):
            with open(report_path, 'r', encoding='utf-8') as file:
                report_data = json.load(file)
            index = self._process_report(report_data)
            faiss_file_path = output_dir / f"{sha1_name}.faiss"
            faiss_bytes = faiss.serialize_index(index)
            with open(faiss_file_path, 'wb') as f:
                f.write(faiss_bytes)

        total_after = len(list(output_dir.glob('*.faiss')))
        print(f"现在向量库总数 {total_after} , 本次新构建 {len(todo_paths)} 个")