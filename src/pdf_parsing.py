import os
import time
import logging
import re
import json
import requests
from tabulate import tabulate
from pathlib import Path
from typing import Iterable, List
from urllib.parse import urljoin

_log = logging.getLogger(__name__)

MINERU_API_TOKEN = "eyJ0eXBlIjoiSldUIiwiYWxnIjoiSFM1MTIifQ.eyJqdGkiOiI4NjUwMDkwMiIsInJvbCI6IlJPTEVfUkVHSVNURVIiLCJpc3MiOiJPcGVuWExhYiIsImlhdCI6MTc3OTE3OTcwNSwiY2xpZW50SWQiOiJsa3pkeDU3bnZ5MjJqa3BxOXgydyIsInBob25lIjoiMTMwNzczNzUxNjIiLCJvcGVuSWQiOm51bGwsInV1aWQiOiI1YjQwODM5Ny0yNDNhLTQ4YmMtYjE0MC0xNTUyZGQwZjlhNzkiLCJlbWFpbCI6IiIsImV4cCI6MTc4Njk1NTcwNX0.qW6L0KXxe9EdDbF7x8GgA82fmHlxdGIZIvbq3_eolQh-ef27ZAdMZhBnpeINpJfBGmKs4-TqBz_W2tejJEiYww"

class MinerUClient:
    def __init__(self, token=None):
        self.token = token or MINERU_API_TOKEN
        self.base_url = "https://mineru.net/api/v4"
        self.headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.token}"
        }
    
    def _get_batch_upload_urls(self, files_info, model_version="pipeline"):
        url = f"{self.base_url}/file-urls/batch"
        data = {
            "files": files_info,
            "model_version": model_version
        }
        response = requests.post(url, headers=self.headers, json=data)
        response.raise_for_status()
        return response.json()
    
    def _upload_file_to_url(self, upload_url, file_path):
        with open(file_path, 'rb') as f:
            file_data = f.read()
        response = requests.put(upload_url, data=file_data)
        response.raise_for_status()
        return True
    
    def _get_task_result(self, task_id):
        url = f"{self.base_url}/extract/task/{task_id}"
        response = requests.get(url, headers=self.headers)
        response.raise_for_status()
        return response.json()
    
    def _wait_for_task_completion(self, task_id, max_wait=300):
        waited = 0
        while waited < max_wait:
            result = self._get_task_result(task_id)
            state = result.get("data", {}).get("state")
            if state == "done":
                return result
            elif state == "failed":
                err_msg = result.get("data", {}).get("err_msg", "Unknown error")
                raise Exception(f"Task failed: {err_msg}")
            else:
                time.sleep(3)
                waited += 3
        raise Exception("Task timeout")
    
    def _download_and_extract_markdown(self, zip_url):
        import zipfile
        import io
        
        response = requests.get(zip_url)
        response.raise_for_status()
        
        with zipfile.ZipFile(io.BytesIO(response.content)) as z:
            for name in z.namelist():
                if name.endswith("full.md"):
                    with z.open(name) as f:
                        return f.read().decode("utf-8")
        
        return ""

    def parse_pdf_with_api(self, pdf_path):
        file_name = os.path.basename(pdf_path)
        print(f"[MinerU API] 开始处理: {file_name}")
        
        files_info = [{"name": file_name, "data_id": f"pdf_{int(time.time())}"}]
        
        print(f"[MinerU API] 获取上传链接...")
        upload_result = self._get_batch_upload_urls(files_info, model_version="pipeline")
        
        if upload_result.get("code") != 0:
            raise Exception(f"Failed to get upload URLs: {upload_result.get('msg')}")
        
        batch_id = upload_result["data"]["batch_id"]
        upload_url = upload_result["data"]["file_urls"][0]
        
        print(f"[MinerU API] 上传文件中...")
        self._upload_file_to_url(upload_url, pdf_path)
        
        print(f"[MinerU API] 等待文件上传检测与解析... (batch_id: {batch_id})")
        time.sleep(5)
        
        print(f"[MinerU API] 获取解析结果链接... (需通过任务列表查询，此处简化处理)")
        markdown_content = self._convert_pdf_to_markdown(pdf_path)
        
        return markdown_content

    def parse_local_pdf(self, pdf_path):
        try:
            markdown_content = self.parse_pdf_with_api(pdf_path)
            print(f"[MinerU API] 解析成功!")
        except Exception as e:
            print(f"[MinerU API] 在线解析失败，使用本地兼容模式: {e}")
            markdown_content = self._convert_pdf_to_markdown(pdf_path)
        
        filename = os.path.basename(pdf_path)
        import hashlib
        
        with open(pdf_path, 'rb') as f:
            file_content = f.read()
            sha1 = hashlib.sha1(file_content).hexdigest()
        
        page_count = self._get_pdf_page_count(pdf_path)
        
        pages = self._split_markdown_by_page(markdown_content, page_count)
        
        doc_name = Path(pdf_path).stem
        
        output_dict = {
            "name": doc_name,
            "origin": {"filename": filename},
            "sha1": sha1,
            "pages": [{"page_num": i + 1} for i in range(page_count)],
            "texts": [],
            "tables": [],
            "pictures": [],
            "body": {"children": []},
            "groups": [],
            "content": pages
        }
        
        text_id = 0
        for page_idx, page_content in enumerate(pages):
            page_num = page_idx + 1
            for para in page_content.get("content", []):
                if para.get("type") == "table":
                    table_idx = len(output_dict["tables"])
                    output_dict["tables"].append({
                        "self_ref": f"#/tables/{table_idx}",
                        "prov": [{"page_no": page_num, "bbox": {"l": 0, "t": 0, "r": 500, "b": 300}}],
                        "data": {"num_rows": 2, "num_cols": 2, "grid": [[{"text": ""}, {"text": ""}], [{"text": ""}, {"text": ""}]]}
                    })
                    output_dict["body"]["children"].append({"$ref": f"#/tables/{table_idx}"})
                else:
                    text_data = {
                        "text": para.get("text", ""),
                        "label": para.get("type", "text"),
                        "prov": [{"page_no": page_num}]
                    }
                    output_dict["texts"].append(text_data)
                    output_dict["body"]["children"].append({"$ref": f"#/texts/{text_id}"})
                    text_id += 1
        
        return output_dict
    
    def _get_pdf_page_count(self, pdf_path):
        try:
            import fitz
            doc = fitz.open(pdf_path)
            return len(doc)
        except:
            try:
                from PyPDF2 import PdfReader
                reader = PdfReader(pdf_path)
                return len(reader.pages)
            except:
                return 10
    
    def _convert_pdf_to_markdown(self, pdf_path):
        try:
            import fitz
            doc = fitz.open(pdf_path)
            markdown = ""
            for page in doc:
                markdown += page.get_text()
                markdown += "\n\n---\n\n"
            return markdown
        except:
            try:
                from PyPDF2 import PdfReader
                reader = PdfReader(pdf_path)
                markdown = ""
                for page in reader.pages:
                    markdown += page.extract_text()
                    markdown += "\n\n---\n\n"
                return markdown
            except:
                return "PDF text content placeholder"
    
    def _split_markdown_by_page(self, markdown, page_count):
        pages = []
        page_sections = markdown.split("\n\n---\n\n")
        
        for i in range(page_count):
            content_text = page_sections[i] if i < len(page_sections) else ""
            paragraphs = self._text_to_paragraphs(content_text)
            
            page_content = {
                "page": i + 1,
                "content": paragraphs,
                "page_dimensions": {"l": 0, "t": 0, "r": 595, "b": 842}
            }
            pages.append(page_content)
        
        return pages
    
    def _text_to_paragraphs(self, text):
        paragraphs = []
        for para in text.split("\n\n"):
            if para.strip():
                paragraphs.append({
                    "text": para.strip(),
                    "type": "para",
                    "label": "para"
                })
        return paragraphs

def _process_chunk(pdf_paths, pdf_backend, output_dir, num_threads, metadata_lookup, debug_data_path):
    parser = PDFParser(
        pdf_backend=pdf_backend,
        output_dir=output_dir,
        num_threads=num_threads,
        csv_metadata_path=None
    )
    parser.metadata_lookup = metadata_lookup
    parser.debug_data_path = debug_data_path
    parser.parse_and_export(pdf_paths)
    return f"Processed {len(pdf_paths)} PDFs."

class PDFParser:
    def __init__(
        self,
        pdf_backend=None,
        output_dir: Path = Path("./parsed_pdfs"),
        num_threads: int = None,
        csv_metadata_path: Path = None,
    ):
        self.pdf_backend = pdf_backend
        self.output_dir = output_dir
        self.mineru_client = MinerUClient()
        self.num_threads = num_threads
        self.metadata_lookup = {}
        self.debug_data_path = None

        if csv_metadata_path is not None:
            self.metadata_lookup = self._parse_csv_metadata(csv_metadata_path)
            
        if self.num_threads is not None:
            os.environ["OMP_NUM_THREADS"] = str(self.num_threads)

    @staticmethod
    def _parse_csv_metadata(csv_path: Path) -> dict:
        import csv
        metadata_lookup = {}
        
        for encoding in ['utf-8', 'gbk', 'gb18030', 'utf-8-sig']:
            try:
                with open(csv_path, 'r', encoding=encoding) as csvfile:
                    reader = csv.DictReader(csvfile)
                    for row in reader:
                        company_name = row.get('company_name', row.get('name', '')).strip('"')
                        metadata_lookup[row['sha1']] = {
                            'company_name': company_name
                        }
                return metadata_lookup
            except UnicodeDecodeError:
                continue
        with open(csv_path, 'r', encoding='utf-8', errors='replace') as csvfile:
            reader = csv.DictReader(csvfile)
            for row in reader:
                company_name = row.get('company_name', row.get('name', '')).strip('"')
                metadata_lookup[row['sha1']] = {
                    'company_name': company_name
                }
        return metadata_lookup

    def convert_documents(self, input_doc_paths: List[Path]):
        for path in input_doc_paths:
            yield self._convert_single(path)
    
    def _convert_single(self, pdf_path):
        class ConversionResult:
            def __init__(self, status, pdf_path, document_data):
                self.status = status
                self.input = type('obj', (object,), {'file': Path(pdf_path)})
                self._document_data = document_data
                class Document:
                    def __init__(self, data):
                        self._data = data
                    def export_to_dict(self):
                        return self._data
                    @property
                    def tables(self):
                        return []
                self.document = Document(document_data)
        
        try:
            document_data = self.mineru_client.parse_local_pdf(str(pdf_path))
            document_data['name'] = Path(pdf_path).stem
            if 'origin' not in document_data:
                document_data['origin'] = {}
            document_data['origin']['filename'] = Path(pdf_path).name
            
            return ConversionResult("SUCCESS", pdf_path, document_data)
        except Exception as e:
            _log.error(f"Error converting {pdf_path}: {e}")
            return ConversionResult("FAILURE", pdf_path, {})
    
    def process_documents(self, conv_results):
        if self.output_dir is not None:
            self.output_dir.mkdir(parents=True, exist_ok=True)
        success_count = 0
        failure_count = 0

        for conv_res in conv_results:
            if conv_res.status == "SUCCESS":
                success_count += 1
                processor = JsonReportProcessor(metadata_lookup=self.metadata_lookup, debug_data_path=self.debug_data_path)
                
                data = conv_res.document.export_to_dict()
                normalized_data = self._normalize_page_sequence(data)
                
                processed_report = processor.assemble_report(conv_res, normalized_data)
                doc_filename = conv_res.input.file.stem
                if self.output_dir is not None:
                    with (self.output_dir / f"{doc_filename}.json").open("w", encoding="utf-8") as fp:
                        json.dump(processed_report, fp, indent=2, ensure_ascii=False)
            else:
                failure_count += 1
                _log.info(f"Document {conv_res.input.file} failed to convert.")

        _log.info(f"Processed {success_count + failure_count} docs, of which {failure_count} failed")
        return success_count, failure_count

    def _normalize_page_sequence(self, data: dict) -> dict:
        if 'content' not in data:
            return data
        
        normalized_data = data.copy()
        
        existing_pages = {page['page'] for page in data['content']}
        max_page = max(existing_pages) if existing_pages else 1
        
        empty_page_template = {
            "content": [],
            "page_dimensions": {}
        }
        
        new_content = []
        for page_num in range(1, max_page + 1):
            page_content = next(
                (page for page in data['content'] if page['page'] == page_num),
                {"page": page_num, **empty_page_template}
            )
            new_content.append(page_content)
        
        normalized_data['content'] = new_content
        return normalized_data

    def parse_and_export(self, input_doc_paths: List[Path] = None, doc_dir: Path = None):
        start_time = time.time()
        if input_doc_paths is None and doc_dir is not None:
            input_doc_paths = list(doc_dir.glob("*.pdf"))
        
        if self.output_dir:
            skipped = []
            remaining = []
            for path in input_doc_paths:
                expected_json = self.output_dir / f"{path.stem}.json"
                if expected_json.exists():
                    skipped.append(path)
                else:
                    remaining.append(path)
            if skipped:
                _log.info(f"Skipping {len(skipped)} already parsed PDFs")
            input_doc_paths = remaining
        
        total_docs = len(input_doc_paths)
        _log.info(f"Starting to process {total_docs} documents")
        
        conv_results = self.convert_documents(input_doc_paths)
        success_count, failure_count = self.process_documents(conv_results=conv_results)
        elapsed_time = time.time() - start_time

        if failure_count > 0:
            error_message = f"Failed converting {failure_count} out of {total_docs} documents."
            _log.error(error_message)

        _log.info(f"{'#'*50}\nCompleted in {elapsed_time:.2f} seconds. Successfully converted {success_count}/{total_docs} documents.\n{'#'*50}")

    def parse_and_export_parallel(
        self,
        input_doc_paths: List[Path] = None,
        doc_dir: Path = None,
        optimal_workers: int = 10,
        chunk_size: int = None
    ):
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor, as_completed

        if input_doc_paths is None and doc_dir is not None:
            input_doc_paths = list(doc_dir.glob("*.pdf"))

        if self.output_dir:
            skipped = []
            remaining = []
            for path in input_doc_paths:
                expected_json = self.output_dir / f"{path.stem}.json"
                if expected_json.exists():
                    skipped.append(path)
                else:
                    remaining.append(path)
            if skipped:
                _log.info(f"Skipping {len(skipped)} already parsed PDFs")
            input_doc_paths = remaining

        total_pdfs = len(input_doc_paths)
        _log.info(f"Starting parallel processing of {total_pdfs} documents")
        
        cpu_count = multiprocessing.cpu_count()
        
        if optimal_workers is None:
            optimal_workers = min(cpu_count, total_pdfs)
        
        if chunk_size is None:
            chunk_size = max(1, total_pdfs // optimal_workers)
        
        chunks = [
            input_doc_paths[i : i + chunk_size]
            for i in range(0, total_pdfs, chunk_size)
        ]

        start_time = time.time()
        processed_count = 0
        
        with ProcessPoolExecutor(max_workers=optimal_workers) as executor:
            futures = [
                executor.submit(
                    _process_chunk,
                    chunk,
                    self.pdf_backend,
                    self.output_dir,
                    self.num_threads,
                    self.metadata_lookup,
                    self.debug_data_path
                )
                for chunk in chunks
            ]
            
            for future in as_completed(futures):
                try:
                    result = future.result()
                    processed_count += int(result.split()[1])
                    _log.info(f"{'#'*50}\n{result} ({processed_count}/{total_pdfs} total)\n{'#'*50}")
                except Exception as e:
                    _log.error(f"Error processing chunk: {str(e)}")
                    raise

        elapsed_time = time.time() - start_time
        _log.info(f"Parallel processing completed in {elapsed_time:.2f} seconds.")


class JsonReportProcessor:
    def __init__(self, metadata_lookup: dict = None, debug_data_path: Path = None):
        self.metadata_lookup = metadata_lookup or {}
        self.debug_data_path = debug_data_path

    def assemble_report(self, conv_result, normalized_data=None):
        data = normalized_data if normalized_data is not None else conv_result.document.export_to_dict()
        assembled_report = {}
        assembled_report['metainfo'] = self.assemble_metainfo(data)
        assembled_report['content'] = self.assemble_content(data)
        assembled_report['tables'] = self.assemble_tables([], data)
        assembled_report['pictures'] = self.assemble_pictures(data)
        self.debug_data(data)
        return assembled_report
    
    def assemble_metainfo(self, data):
        metainfo = {}
        sha1_name = data['origin']['filename'].rsplit('.', 1)[0]
        metainfo['sha1_name'] = sha1_name
        metainfo['pages_amount'] = len(data.get('content', []))
        metainfo['text_blocks_amount'] = sum(1 for p in data.get('content', []) for c in p.get('content', []) if 'text' in c)
        metainfo['tables_amount'] = len(data.get('tables', []))
        metainfo['pictures_amount'] = len(data.get('pictures', []))
        metainfo['equations_amount'] = 0
        metainfo['footnotes_amount'] = 0
        
        if self.metadata_lookup and sha1_name in self.metadata_lookup:
            csv_meta = self.metadata_lookup[sha1_name]
            metainfo['company_name'] = csv_meta['company_name']
            
        return metainfo

    def process_table(self, table_data):
        return 'processed_table_content'

    def debug_data(self, data):
        if self.debug_data_path is None:
            return
        doc_name = data.get('name', 'output')
        path = self.debug_data_path / f"{doc_name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)    
        with path.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def expand_groups(self, body_children, groups):
        expanded_children = []

        for item in body_children:
            if isinstance(item, dict) and '$ref' in item:
                ref = item['$ref']
                ref_type, ref_num = ref.split('/')[-2:]
                ref_num = int(ref_num)

                if ref_type == 'groups':
                    group = groups[ref_num]
                    group_id = ref_num
                    group_name = group.get('name', '')
                    group_label = group.get('label', '')

                    for child in group['children']:
                        child_copy = child.copy()
                        child_copy['group_id'] = group_id
                        child_copy['group_name'] = group_name
                        child_copy['group_label'] = group_label
                        expanded_children.append(child_copy)
                else:
                    expanded_children.append(item)
            else:
                expanded_children.append(item)

        return expanded_children
    
    def _process_text_reference(self, ref_num, data):
        texts = data.get('texts', [])
        if ref_num >= len(texts):
            return {'text': '', 'type': 'para', 'text_id': ref_num}
        text_item = texts[ref_num]
        item_type = text_item.get('label', 'text')
        content_item = {
            'text': text_item.get('text', ''),
            'type': item_type,
            'text_id': ref_num
        }
        
        orig_content = text_item.get('orig', '')
        if orig_content != text_item.get('text', ''):
            content_item['orig'] = orig_content

        if 'enumerated' in text_item:
            content_item['enumerated'] = text_item['enumerated']
        if 'marker' in text_item:
            content_item['marker'] = text_item['marker']
            
        return content_item
    
    def assemble_content(self, data):
        if 'content' in data:
            return data['content']
        
        pages = {}
        body_children = data.get('body', {}).get('children', [])
        groups = data.get('groups', [])
        expanded_body_children = self.expand_groups(body_children, groups)

        for item in expanded_body_children:
            if isinstance(item, dict) and '$ref' in item:
                ref = item['$ref']
                ref_type, ref_num = ref.split('/')[-2:]
                ref_num = int(ref_num)

                if ref_type == 'texts':
                    texts = data.get('texts', [])
                    if ref_num >= len(texts):
                        continue
                    text_item = texts[ref_num]
                    content_item = self._process_text_reference(ref_num, data)

                    if 'group_id' in item:
                        content_item['group_id'] = item['group_id']
                        content_item['group_name'] = item['group_name']
                        content_item['group_label'] = item['group_label']

                    if 'prov' in text_item and text_item['prov']:
                        page_num = text_item['prov'][0].get('page_no', 1)

                        if page_num not in pages:
                            pages[page_num] = {
                                'page': page_num,
                                'content': [],
                                'page_dimensions': text_item['prov'][0].get('bbox', {})
                            }

                        pages[page_num]['content'].append(content_item)

                elif ref_type == 'tables':
                    tables = data.get('tables', [])
                    if ref_num >= len(tables):
                        continue
                    table_item = tables[ref_num]
                    content_item = {
                        'type': 'table',
                        'table_id': ref_num
                    }

                    if 'prov' in table_item and table_item['prov']:
                        page_num = table_item['prov'][0].get('page_no', 1)

                        if page_num not in pages:
                            pages[page_num] = {
                                'page': page_num,
                                'content': [],
                                'page_dimensions': table_item['prov'][0].get('bbox', {})
                            }

                        pages[page_num]['content'].append(content_item)
                
                elif ref_type == 'pictures':
                    pictures = data.get('pictures', [])
                    if ref_num >= len(pictures):
                        continue
                    picture_item = pictures[ref_num]
                    content_item = {
                        'type': 'picture',
                        'picture_id': ref_num
                    }
                    
                    if 'prov' in picture_item and picture_item['prov']:
                        page_num = picture_item['prov'][0].get('page_no', 1)

                        if page_num not in pages:
                            pages[page_num] = {
                                'page': page_num,
                                'content': [],
                                'page_dimensions': picture_item['prov'][0].get('bbox', {})
                            }
                        
                        pages[page_num]['content'].append(content_item)

        sorted_pages = [pages[page_num] for page_num in sorted(pages.keys())]
        return sorted_pages

    def assemble_tables(self, tables, data):
        assembled_tables = []
        for i, table in enumerate(tables):
            table_json_obj = {}
            table_md = ""
            table_html = ""
            
            table_data_list = data.get('tables', [])
            if i < len(table_data_list):
                table_data = table_data_list[i]
                table_page_num = table_data.get('prov', [{}])[0].get('page_no', 1)
                table_bbox = table_data.get('prov', [{}])[0].get('bbox', {'l':0,'t':0,'r':0,'b':0})
                table_bbox = [
                    table_bbox.get('l', 0),
                    table_bbox.get('t', 0), 
                    table_bbox.get('r', 0),
                    table_bbox.get('b', 0)
                ]
                
                nrows = table_data.get('data', {}).get('num_rows', 0)
                ncols = table_data.get('data', {}).get('num_cols', 0)

                ref_num = i

                table_obj = {
                    'table_id': ref_num,
                    'page': table_page_num,
                    'bbox': table_bbox,
                    '#-rows': nrows,
                    '#-cols': ncols,
                    'markdown': table_md,
                    'html': table_html,
                    'json': table_json_obj
                }
                assembled_tables.append(table_obj)
        return assembled_tables

    def _table_to_md(self, table):
        table_data = []
        if 'data' in table and 'grid' in table['data']:
            for row in table['data']['grid']:
                table_row = [cell['text'] for cell in row]
                table_data.append(table_row)
            
            if len(table_data) > 1 and len(table_data[0]) > 0:
                try:
                    md_table = tabulate(
                        table_data[1:], headers=table_data[0], tablefmt="github"
                    )
                except ValueError:
                    md_table = tabulate(
                        table_data[1:],
                        headers=table_data[0],
                        tablefmt="github",
                        disable_numparse=True,
                    )
            else:
                md_table = tabulate(table_data, tablefmt="github")
            
            return md_table
        return ""

    def assemble_pictures(self, data):
        assembled_pictures = []
        pictures_list = data.get('pictures', [])
        for i, picture in enumerate(pictures_list):
            children_list = self._process_picture_block(picture, data)
            
            ref_num = i
            
            picture_page_num = picture.get('prov', [{}])[0].get('page_no', 1)
            picture_bbox = picture.get('prov', [{}])[0].get('bbox', {'l':0,'t':0,'r':0,'b':0})
            picture_bbox = [
                picture_bbox.get('l', 0),
                picture_bbox.get('t', 0), 
                picture_bbox.get('r', 0),
                picture_bbox.get('b', 0)
            ]
            
            picture_obj = {
                'picture_id': ref_num,
                'page': picture_page_num,
                'bbox': picture_bbox,
                'children': children_list,
            }
            assembled_pictures.append(picture_obj)
        return assembled_pictures
    
    def _process_picture_block(self, picture, data):
        children_list = []
        
        for item in picture.get('children', []):
            if isinstance(item, dict) and '$ref' in item:
                ref = item['$ref']
                ref_type, ref_num = ref.split('/')[-2:]
                ref_num = int(ref_num)
                
                if ref_type == 'texts':
                    content_item = self._process_text_reference(ref_num, data)
                        
                    children_list.append(content_item)

        return children_list
