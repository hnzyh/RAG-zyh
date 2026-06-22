# req_debug_path2.py
import logging
logging.basicConfig(level='DEBUG')

from dotenv import load_dotenv
load_dotenv()
import os
import dashscope
from dashscope import TextEmbedding
dashscope.api_key = os.getenv("DASHSCOPE_API_KEY")

# 检查下 dashscope 有没有设置 base_url 什么的
print('=== DASHSCOPE BASE URL/ENV?')
for k in ['DASHSCOPE_API_KEY','DASHSCOPE_BASE_URL','OPENAI_BASE_URL','API_BASE_URL']:
    print(k, ':', repr(os.getenv(k))[:60] if os.getenv(k) else None)

print('\n=== TEST1: model="text-embedding-v4" ===')
r = TextEmbedding.call(model="text-embedding-v4", input=['hi'])
print('Status:', getattr(r, 'status_code', 'NONE'), 'type', type(r))
if hasattr(r, 'status_code') and r.status_code != 200:
    print('Response:', str(r)[:500])
