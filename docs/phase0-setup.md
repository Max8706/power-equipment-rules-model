# Phase 0 环境搭建操作手册

## 1. Python 虚拟环境

```bash
cd "D:\个人知识库\project\数字孪生规则模型-知识底座构建"
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS/Linux
pip install -r requirements.txt
```

## 2. 配置环境变量

```bash
cp .env.example .env
# 编辑 .env，选择 LLM_BACKEND（默认 claude_code 无需额外配置）
```

**LLM 后端三选一：**

| 后端 | 前提条件 | 需要配置 |
|------|---------|---------|
| `claude_code`（默认） | Claude Code Pro 订阅，已安装 `claude` CLI | 无 |
| `gemini` | Gemini 订阅，已安装 `gemini` CLI | `GEMINI_MODEL`（可选，默认 gemini-2.5-pro） |
| `opencode` | OpenCode 账号（免费模型：MiniMax 2.5） | `OPENCODE_API_KEY` |

## 3. 符号推理引擎

使用 **pyDatalog**（纯 Python，随 `pip install -r requirements.txt` 自动安装），无需安装任何本地二进制。

## 4. SPARQL 服务（Phase 3 才需要，现在跳过）

**Phase 1/2 使用 rdflib 内存模式，无需外部 SPARQL 服务。**

Phase 3 到来时再按需选择：

- **方案 A（推荐）**：下载 Oxigraph 独立二进制（无需 Docker）
  - 下载地址：`https://github.com/oxigraph/oxigraph/releases`
  - 选择 `oxigraph_server-x86_64-pc-windows-msvc.zip`，解压后直接运行：
  ```bash
  oxigraph_server --location data/oxigraph serve
  ```

- **方案 B**：继续使用 rdflib 内存图 + 内置 SPARQL，适合开发阶段

## 5. 初始化 Evidence 数据库

```bash
python src/pipeline/init_db.py
# 预期输出：Evidence DB initialized: data/evidence/doc_index.db
```

## 6. 运行环境冒烟测试

```bash
pytest src/tests/test_environment.py -v
```

**预期通过项：**
- `test_owlready2` ✓
- `test_rdflib` ✓
- `test_pyshacl` ✓
- `test_fastapi` ✓
- `test_pydantic` ✓
- `test_anthropic` ✓
- `test_httpx` ✓
- `test_dotenv` ✓
- `test_schema_four_dim_ext_parseable` ✓
- `test_schema_base_cim_parseable` ✓
- `test_schema_core_relations_parseable` ✓
- `test_llm_backend_import` ✓
- `test_pydatalog` ✓

## 7. 验证 Schema 骨架文件

```bash
python -c "
from rdflib import Graph
for f in ['schema/four_dim_ext.owl', 'schema/base_cim.ttl', 'schema/core_relations.ttl']:
    g = Graph()
    g.parse(f, format='turtle')
    print(f'OK {f}: {len(g)} triples')
"
```

## Phase 0 完成标准

- [ ] `pip install -r requirements.txt` 无报错
- [ ] `.env` 已从 `.env.example` 复制并按需配置
- [ ] pyDatalog 已安装（随 pip install 自动完成）
- [ ] `pytest src/tests/test_environment.py -v` 全部通过（Prolog 测试视安装情况）
- [ ] `data/evidence/doc_index.db` 已生成
