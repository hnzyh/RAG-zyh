#!/usr/bin/env python
# coding: utf-8

import os
import json
import dashscope
from dotenv import load_dotenv

load_dotenv()
DASHSCOPE_API_KEY = os.getenv('DASHSCOPE_API_KEY')
if DASHSCOPE_API_KEY:
    dashscope.api_key = DASHSCOPE_API_KEY


def get_completion(prompt, model="qwen-turbo-latest"):
    messages = [{"role": "user", "content": prompt}]
    response = dashscope.Generation.call(
        model=model,
        messages=messages,
        result_format='message',
        temperature=0,
    )
    return response.output.choices[0].message.content


class QueryRewriter:
    """Query改写器 - 6种改写策略封装"""
    
    def __init__(self, model="qwen-turbo-latest"):
        self.model = model
    
    def rewrite_context_dependent_query(self, current_query, conversation_history=""):
        """上下文依赖型Query改写（多轮补全指代）"""
        instruction = """
你是一个智能的查询优化助手。请分析用户的当前问题以及前序对话历史，判断当前问题是否依赖于上下文。
如果依赖，请将当前问题改写成一个独立的、包含所有必要上下文信息的完整问题。
如果不依赖，直接返回原问题。
"""
        prompt = f"""
### 指令 ###
{instruction}

### 对话历史 ###
{conversation_history or "无历史"}

### 当前问题 ###
{current_query}

### 改写后的问题 ###
请直接输出改写后的问题，不要有其他解释性内容。
"""
        result = get_completion(prompt, self.model)
        return result.strip()
    
    def rewrite_ambiguous_reference_query(self, current_query, conversation_history=""):
        """模糊指代型Query改写（消除"它/这个/都/他们"）"""
        instruction = """
你是一个消除语言歧义的专家。请分析用户的当前问题和对话历史，找出问题中 "都"、"它"、"这个"、"他们" 等模糊指代词具体指向的对象。
然后，将这些指代词替换为明确的对象名称，生成一个清晰、无歧义的新问题。
"""
        prompt = f"""
### 指令 ###
{instruction}

### 对话历史 ###
{conversation_history or "无历史"}

### 当前问题 ###
{current_query}

### 改写后的问题 ###
请直接输出改写后的问题，不要有其他解释性内容。
"""
        result = get_completion(prompt, self.model)
        return result.strip()
    
    def rewrite_multi_intent_query(self, query):
        """多意图型Query改写 - 分解查询（一个复杂的拆成多个简单的）"""
        instruction = """
你是一个任务分解机器人。请将用户的复杂问题分解成多个独立的、可以单独回答的简单问题。
以JSON数组格式输出，例如：["问题1", "问题2", "问题3"]。
如果不是复杂多意图问题，则返回仅包含当前问题的单元素数组。
"""
        prompt = f"""
### 指令 ###
{instruction}

### 原始问题 ###
{query}

### 分解后的问题列表 ###
JSON格式数组:
"""
        response = get_completion(prompt, self.model)
        try:
            json_str = response.strip()
            start = json_str.find('[')
            end = json_str.rfind(']') + 1
            if start >= 0 and end > start:
                parsed = json.loads(json_str[start:end])
                if isinstance(parsed, list) and len(parsed) > 0:
                    return parsed
        except:
            pass
        return [query]
    
    def auto_rewrite_query(self, query, query_context="", company_name=""):
        """针对本项目证券年报场景的特定改写"""
        instruction = f"""
你是一个证券年报分析场景的查询优化专家。

当前正在分析的上市公司为：{company_name if company_name else "待识别"}

请针对这个特定场景进行查询优化，以更好地匹配年报的内容特点：
1. 如果问题有歧义或模糊，补全到可以明确检索的程度
2. 补充相关的行业/证券术语同义词，比如"主营业务"="营业收入"、"毛利"="毛利率"等
3. 让问题更具体，可以检索到更相关的上下文

请返回JSON格式：
{{
    "rewritten_query": "改写后的查询字符串",
    "is_rewritten": true/false,
    "rewrite_reason": "改写的依据说明"
}}
"""
        prompt = f"""
### 指令 ###
{instruction}

### 上下文补充 ###
{query_context if query_context else "无额外上下文"}

### 用户原始查询 ###
{query}

### JSON分析结果 ###
"""
        response = get_completion(prompt, self.model)
        try:
            start = response.find('{')
            end = response.rfind('}') + 1
            if start >= 0 and end > start:
                parsed = json.loads(response[start:end])
                if parsed.get('is_rewritten', False) and parsed.get('rewritten_query'):
                    return parsed['rewritten_query']
        except:
            pass
        return query
    
    def enhance_query_retrieval(self, query, company_name=""):
        """向量检索前增强：最常用的简单模式 - 补全公司名场景"""
        simple = f'"{company_name}" {query}' if company_name else query
        return simple, company_name
    
    def rewrite_for_conversation(self, current_query, conversation_history=None, company_name=""):
        """
        对话流水线改写总入口（就是你要的上下文依赖触发）
        pipeline: 
            1) 上下文依赖型改写 → 补全省略的指代/主语/实体
            2) 模糊指代型改写 → 消除 它/这个/都/他们
            3) 证券场景专用改写 → 同义词补充/消歧义
        
        返回: dict(rewritten_query, steps=[每一步结果])
        """
        history_text = ""
        if conversation_history and isinstance(conversation_history, list):
            history_text = "\n".join([f"轮次{k+1}: {x}" for k,x in enumerate(conversation_history[-5:])])
        
        step1 = current_query
        step2 = self.rewrite_context_dependent_query(current_query, conversation_history=history_text)
        step3 = self.rewrite_ambiguous_reference_query(step2, conversation_history=history_text)
        step4 = self.auto_rewrite_query(step3, query_context=history_text, company_name=company_name)
        
        # 日志给 UI 展示每一步的改写
        steps = [
            dict(step=1, name="原始查询", query=step1, changed=False),
            dict(step=2, name="上下文依赖补全", query=step2, changed=(step1 != step2)),
            dict(step=3, name="模糊指代消除", query=step3, changed=(step2 != step3)),
            dict(step=4, name="证券场景改写", query=step4, changed=(step3 != step4)),
        ]
        final_query = step4
        is_rewritten = final_query != current_query
        return dict(
            rewritten_query=final_query,
            is_rewritten=is_rewritten,
            steps=steps,
            conversation_history_provided=history_text
        )
