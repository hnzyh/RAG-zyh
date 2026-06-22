import streamlit as st
from dotenv import load_dotenv
from pathlib import Path
from pyprojroot import here
import os

load_dotenv()

from src.retrieval import VectorRetriever
from src.questions_processing import QuestionsProcessor

def init_rag_system():
    root_path = here() / "data" / "stock_data"
    vector_db_dir = root_path / "databases/vector_dbs"
    documents_dir = root_path / "databases/chunked_reports"
    subset_path = root_path / "subset.csv"
    
    retriever = VectorRetriever(vector_db_dir, documents_dir)
    
    processor = QuestionsProcessor(
        vector_db_dir=vector_db_dir,
        documents_dir=documents_dir,
        subset_path=subset_path,
        new_challenge_pipeline=True,
        parent_document_retrieval=True
    )
    
    return retriever, processor

st.set_page_config(page_title="RAG Challenge 2", layout="wide")

st.markdown("""
    <style>
    .main-header {
        background: linear-gradient(90deg, #7c3aed 0%, #ec4899 100%);
        padding: 2rem;
        border-radius: 12px;
        text-align: center;
        margin-bottom: 2rem;
    }
    .main-header h1 {
        color: white;
        font-size: 1.8rem;
        margin-bottom: 0.5rem;
    }
    .main-header p {
        color: rgba(255, 255, 255, 0.9);
        font-size: 0.9rem;
    }
    .info-box {
        background-color: #f1f5f9;
        border-radius: 8px;
        padding: 1rem;
        margin-bottom: 1rem;
    }
    .summary-box {
        background-color: #dcfce7;
        border-radius: 8px;
        padding: 1rem;
        margin-bottom: 1rem;
        border-left: 4px solid #22c55e;
    }
    .step-box {
        background-color: #e0e7ff;
        border-radius: 8px;
        padding: 1rem;
        margin-bottom: 0.5rem;
    }
    </style>
""", unsafe_allow_html=True)

if 'processor' not in st.session_state:
    with st.spinner("正在初始化RAG系统..."):
        retriever, processor = init_rag_system()
        st.session_state['processor'] = processor
        st.session_state['retriever'] = retriever
        st.success("RAG系统初始化完成！")

processor = st.session_state['processor']

st.markdown("""
<div class="main-header">
    <h1>🚀 RAG Challenge 2</h1>
    <p>基于深度RAG系统 | 支持多公司年报问答 | 向量检索+LLM推理</p>
</div>
""", unsafe_allow_html=True)

col1, col2 = st.columns([1, 3])

with col1:
    st.subheader("查询设置")
    question = st.text_area("输入问题", "中芯国际的2024年主营业务是多少？", height=90)
    
    enable_rewrite = st.checkbox("启用 QueryRewrite 检索增强", value=True, help="上下文依赖补全 / 模糊指代消除 / 证券同义词补充")
    processor.enable_query_rewrite = enable_rewrite
    
    col_a, col_b = st.columns([1, 1])
    with col_a:
        if st.button("生成答案", use_container_width=True):
            if question.strip():
                with st.spinner("正在检索并生成答案..."):
                    try:
                        result = processor.process_question(question, "string")
                        st.session_state['result'] = result
                        st.session_state['query_rewrite_log'] = processor.last_query_rewrite_log
                        st.session_state['conv_history'] = processor.conversation_history.copy()
                    except Exception as e:
                        st.error(f"处理失败: {str(e)}")
            else:
                st.warning("请输入问题")
    with col_b:
        if st.button("清空多轮历史", use_container_width=True, type="primary"):
            processor.conversation_history = []
            processor.last_company_name = ""
            for k in ['result', 'query_rewrite_log', 'conv_history']:
                if k in st.session_state:
                    del st.session_state[k]
            st.success("上下文历史已清空！")
    
    if 'conv_history' in st.session_state and st.session_state['conv_history']:
        with st.expander(f"📜 多轮历史（共{len(st.session_state['conv_history'])//2}轮）", expanded=False):
            st.text('\n'.join(st.session_state['conv_history']))
    
    if 'query_rewrite_log' in st.session_state:
        log = st.session_state['query_rewrite_log']
        st.caption("🔄 QueryRewrite 四步流水线状态")
        
        # 显示每一步改写（chatpdf-ai-programming.py 的策略生效）
        steps = log.get('steps', [])
        rewritten = log.get('is_rewritten', False)
        
        if steps:
            _chg = 0
            for row in steps:
                changed = row.get('changed', False)
                if changed:
                    _chg += 1
                    st.success(f"""✅ {row['step']}) {row['name']}\n    「{row['query']}」""")
                else:
                    st.info(f"""ℹ️ {row['step']}) {row['name']}\n    「{row['query']}」""")
            
            if rewritten:
                st.success(f"🎉 改写生效！共触发 {_chg} 处改写\n\n最终检索用查询：「{log.get('rewritten_query','')}」")
            elif _chg > 0:
                st.warning(f"改写流水线执行完毕，中间有替换，但最终和原查询等价")
            else:
                st.info("流水线执行完毕，不需要额外改写")

with col2:
    st.subheader("检索结果")
    
    if 'result' in st.session_state:
        result = st.session_state['result']
        
        st.markdown("#### 最终答案")
        final_answer = result.get('final_answer', '')
        if final_answer:
            st.info(final_answer)
        else:
            st.write("暂无法生成答案")
        
        steps = result.get('step_by_step_analysis', '')
        with st.expander("📝 分步推理（点击展开查看）", expanded=False):
            if steps:
                step_list = steps.split('\n')
                rendered = 0
                for i, step in enumerate(step_list, 1):
                    step = step.strip()
                    if step and not step.startswith('##'):
                        rendered += 1
                        cleaned_step = step.replace(str(i) + '. ', '').replace(f"{i}.", '')
                        st.markdown(f"""<div class="step-box"><strong>{rendered}.</strong> {cleaned_step}</div>""", unsafe_allow_html=True)
            else:
                st.write("无分步推理内容")
        
        summary = result.get('reasoning_summary', '')
        with st.expander("📊 推理摘要（点击展开查看）", expanded=False):
            if summary:
                st.markdown(f"""<div class="summary-box">{summary}</div>""", unsafe_allow_html=True)
            else:
                st.write("无推理摘要内容")
        
        pages = result.get('relevant_pages', [])
        st.caption("📄 参考页面")
        if pages:
            st.write(f"{', '.join(map(str, pages))}")
        else:
            st.write("暂无相关页面")
    else:
        st.info("请在左侧输入问题并点击生成答案按钮")