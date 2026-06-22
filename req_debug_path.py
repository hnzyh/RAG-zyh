# req_debug_path.py
# http.client 补丁，打印 Request URL path:
import http.client as http_client_old

old_send = http_client_old.HTTPConnection.send
def debug_send(self, data):
    if hasattr(data, 'decode'):
        s = data.decode('utf-8', errors='replace')[:500
        if 'POST' in s or 'GET' in s: print('>>> REQUEST FIRST LINES:')
        for l in s.split('\n')[:10]: print(repr(l))
    return old_send(self, data)
http_client_old.HTTPConnection.send = debug_send

from dotenv import load_dotenv
load_dotenv()
import os
import dashscope
from dashscope import TextEmbedding
dashscope.api_key = os.getenv("DASHSCOPE_API_KEY")

import logging
logging.basicConfig(level='DEBUG')

print('\n=== ingestion 调用看看111')
r = TextEmbedding.call(model="text-embedding-v4", input=['hello'])
print('Status:', r.status_code if hasattr(r, 'status_code') else r)
