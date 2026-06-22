import requests
import time
import zipfile
import io
import os

MINERU_API_TOKEN = "eyJ0eXBlIjoiSldUIiwiYWxnIjoiSFM1MTIifQ.eyJqdGkiOiI4NjUwMDkwMiIsInJvbCI6IlJPTEVfUkVHSVNURVIiLCJpc3MiOiJPcGVuWExhYiIsImlhdCI6MTc3OTE3OTcwNSwiY2xpZW50SWQiOiJsa3pkeDU3bnZ5MjJqa3BxOXgydyIsInBob25lIjoiMTMwNzczNzUxNjIiLCJvcGVuSWQiOm51bGwsInV1aWQiOiI1YjQwODM5Ny0yNDNhLTQ4YmMtYjE0MC0xNTUyZGQwZjlhNzkiLCJlbWFpbCI6IiIsImV4cCI6MTc4Njk1NTcwNX0.qW6L0KXxe9EdDbF7x8GgA82fmHlxdGIZIvbq3_eolQh-ef27ZAdMZhBnpeINpJfBGmKs4-TqBz_W2tejJEiYww"

api_key = MINERU_API_TOKEN
base_url = "https://mineru.net/api/v4"


def _get_headers():
    return {
        'Content-Type': 'application/json',
        "Authorization": f"Bearer {api_key}"
    }


def _get_batch_upload_urls(file_name):
    url = f"{base_url}/file-urls/batch"
    files_info = [{"name": file_name, "data_id": f"pdf_{int(time.time())}"}]
    data = {
        "files": files_info,
        "model_version": "pipeline"
    }
    response = requests.post(url, headers=_get_headers(), json=data)
    response.raise_for_status()
    result = response.json()
    if result.get("code") != 0:
        raise Exception(f"Failed to get upload urls: {result.get('msg')}")
    return result["data"]["file_urls"][0]


def _upload_file_to_url(upload_url, file_path):
    with open(file_path, 'rb') as f:
        file_data = f.read()
    response = requests.put(upload_url, data=file_data)
    response.raise_for_status()
    return True


def get_task_id_by_local_pdf(local_pdf_path: str):
    """
    上传本地PDF，再创建mineru解析任务，返回task_id
    """
    file_name = os.path.basename(local_pdf_path)
    upload_url = _get_batch_upload_urls(file_name)
    print(f"[mineru] 拿到上传URL: {file_name}")
    _upload_file_to_url(upload_url, local_pdf_path)
    print(f"[mineru] 已上传OSS，开始提交解析任务...")
    return get_task_id(upload_url, is_url_presigned=True)


def get_task_id(file_url: str, is_ocr: bool = True, enable_formula: bool = False, is_url_presigned: bool = False):
    """
    给定可下载的PDF url，发起mineru解析任务，返回task_id
    """
    url = f'{base_url}/extract/task'

    if is_url_presigned:
        print(f"[mineru] 用已上传的url提交任务")
        data = {
            'url': file_url,
        }
    else:
        data = {
            'url': file_url,
            'is_ocr': is_ocr,
            'enable_formula': enable_formula,
        }

    res = requests.post(url, headers=_get_headers(), json=data)
    print(f"[mineru] /extract/task status_code={res.status_code}")
    result_json = res.json()
    print(f"[mineru] result: {result_json}")

    if "data" in result_json and isinstance(result_json["data"], dict):
        task_id = result_json["data"].get('task_id')
        if task_id:
            return task_id

    if "task_id" in result_json:
        return result_json["task_id"]

    raise Exception(f"Cannot get task_id, response={result_json}")


def get_result(task_id, return_type: str = "markdown", extract_to_dir: str = None):
    """
    轮询直到任务完成，下载full_zip_url并解压出markdown
    
    return_type: 
        - "markdown": 返回markdown字符串,同时保存到本地文件
        - "zip_path": 只下载不删除zip,返回zip文件路径
    """
    url = f'{base_url}/extract/task/{task_id}'

    print(f"[mineru] 开始轮询 task_id={task_id} ...")

    while True:
        res = requests.get(url, headers=_get_headers())
        result = res.json()["data"]
        # print(f"[mineru] 任务状态: {result}")

        state = result.get('state')
        err_msg = result.get('err_msg', '')

        if state in ['pending', 'running']:
            print(f"  任务未完成 state={state}, 等待5秒后重试...")
            time.sleep(5)
            continue

        if err_msg:
            print(f"任务出错: {err_msg}")
            return None

        if state == 'done':
            full_zip_url = result.get('full_zip_url')
            if full_zip_url:
                local_filename = f"{task_id}.zip"
                print(f"开始下载: {full_zip_url}")
                r = requests.get(full_zip_url, stream=True)
                with open(local_filename, 'wb') as f:
                    for chunk in r.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                print(f"下载完成，已保存到: {local_filename}")

                md_content = unzip_file(local_filename, extract_to_dir)

                if return_type == "markdown":
                    if os.path.exists(local_filename):
                        os.remove(local_filename)
                    return md_content
                elif return_type == "zip_path":
                    return local_filename
                else:
                    if os.path.exists(local_filename):
                        os.remove(local_filename)
                    return md_content
            else:
                print("未找到 full_zip_url，无法下载。")
                return None

        print(f"未知状态: {state}")
        return None


def unzip_file(zip_path, extract_dir=None):
    """
    解压zip文件，找出里面的 full.md 返回
    """
    if extract_dir is None:
        extract_dir = zip_path.rstrip('.zip')

    md_content = None

    with zipfile.ZipFile(zip_path, 'r') as zip_ref:
        zip_ref.extractall(extract_dir)
        print(f"已解压到: {extract_dir}")

        for root, dirs, files in os.walk(extract_dir):
            for name in files:
                if name.endswith("full.md"):
                    md_path = os.path.join(root, name)
                    print(f"找到目标文件: {md_path}")
                    with open(md_path, 'r', encoding='utf-8') as f:
                        md_content = f.read()
                    print(f"Markdown长度: {len(md_content)} characters")
                    return md_content

    return md_content


if __name__ == "__main__":
    file_name = '【财报】中芯国际：中芯国际2024年年度报告.pdf'
    file_path = os.path.join(r'd:\学习\AI大模型应用第22期\11-项目实战：企业知识库\RAG-zyh\data\stock_data\pdf_reports', file_name)
    if os.path.exists(file_path):
        task_id = get_task_id_by_local_pdf(file_path)
        print('task_id:', task_id)
        md_result = get_result(task_id, return_type="markdown")
        if md_result:
            print(f"\n成功! 返回markdown前300字符预览:\n{md_result[:300]}")
        else:
            print("没拿到markdown")
    else:
        print(f"文件不存在: {file_path}")
