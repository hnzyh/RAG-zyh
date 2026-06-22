# RAG 企业知识库系统

基于深度 RAG（Retrieval-Augmented Generation）架构的企业年报问答系统，支持多公司年报智能检索与问答。

## 功能特点

- **智能文档处理**：支持 PDF/Word/HTML 等多种格式文档加载与文本分块
- **向量检索**：基于 Faiss 的高效余弦相似度检索，支持父页面全文检索
- **Query Rewrite**：智能查询改写，支持上下文依赖补全、模糊指代消除、证券场景优化
- **多轮对话**：记忆上下文，支持省略主语的连续提问（如"收入结构呢？"）
- **公司名识别**：多层兜底匹配策略，支持中文公司名精准识别
- **结构化输出**：返回最终答案、分步推理、推理摘要、参考页码
- **Streamlit 界面**：直观的可视化问答界面，支持实时交互

## 技术架构

```
用户提问 → QueryRewrite → 公司名识别 → 向量检索 → RAG上下文构建 → LLM生成 → 答案展示
```

### 核心模块

| 模块 | 文件 | 功能 |
|---|---|---|
| 文档加载 | `src/document_loader.py` | PDF/Word/HTML 文档加载 |
| 向量构建 | `src/ingestion.py` | DashScope text-embedding-v4 向量化 |
| 检索引擎 | `src/retrieval.py` | Faiss 向量检索 + BM25 关键词检索 |
| 查询改写 | `src/query_rewriter.py` | 上下文依赖改写、模糊指代消除 |
| 问答处理 | `src/questions_processing.py` | 公司名识别、RAG 上下文构建 |
| API 调用 | `src/api_requests.py` | DashScope Qwen-Turbo LLM 调用 |
| 界面展示 | `streamlit_app.py` | Streamlit 可视化界面 |

### 技术栈

- **向量模型**：DashScope text-embedding-v4（1536维）
- **索引引擎**：Faiss（余弦相似度索引）
- **LLM 模型**：DashScope Qwen-Turbo
- **界面框架**：Streamlit
- **分块策略**：500字符/块，50字符重叠

## 环境配置

### 1. 安装依赖

```bash
git clone <repository-url>
cd RAG-zyh
python -m venv venv
venv\Scripts\Activate.ps1  # Windows PowerShell
pip install -r requirements.txt
```

### 2. 配置 API Key

复制 `.env.example` 并重命名为 `.env`，填入你的 DashScope API Key：

```env
# OpenAI 兼容模式（DashScope通义千问）
OPENAI_API_KEY=你的DashScope_API_KEY
OPENAI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1

# DashScope API（用于 Embedding 和 PDF 解析）
DASHSCOPE_API_KEY=你的DashScope_API_KEY
```

获取 API Key：https://dashscope.console.aliyun.com/apiKey

## 使用方法

### 1. 构建向量数据库（首次运行）

```bash
python -m src.pipeline
```

该命令会执行完整的 pipeline：
1. 加载文档
2. 文本分块
3. 提取元信息
4. 向量化（使用 DashScope text-embedding-v4）
5. 构建 Faiss 索引
6. 持久化存储

### 2. 启动 Streamlit 界面

```bash
streamlit run streamlit_app.py
```

打开浏览器访问 http://localhost:8501，即可开始问答：
- 输入问题（如"中芯国际2024年主营业务是多少？"）
- 点击"生成答案"按钮
- 查看最终答案、分步推理、推理摘要和参考页码

### 3. 增量更新

系统会自动检测已存在的向量数据库，避免重复构建。如需重新构建，删除 `data/stock_data/databases/vector_dbs/` 目录即可。

## 配置说明

### 主要配置项

| 配置项 | 文件 | 说明 |
|---|---|---|
| 向量模型 | `src/ingestion.py:91` | text-embedding-v4（1536维） |
| 批量大小 | `src/ingestion.py:86` | batch_size=6（v4最大允许） |
| 父页面检索 | `src/questions_processing.py:21` | return_parent_pages=True |
| 查询改写 | `src/questions_processing.py:29` | enable_query_rewrite=True |

### Pipeline 配置

`src/pipeline.py` 中提供了多种配置：
- `max_nst_o3m_config`：最佳性能配置，使用 OpenAI o3-mini 模型
- 其他配置可根据需求选择

## 注意事项

- 首次构建向量数据库需要消耗较多 API 调用次数（取决于文档数量和大小）
- 建议使用 GPU 加速（推荐 RTX 4090 及以上）
- `.env` 文件包含敏感信息，不要提交到版本控制
- 系统已通过 `.gitignore` 排除 `.env` 文件
- 代码中已移除所有密钥打印的调试代码，确保安全

## 许可证

MIT License