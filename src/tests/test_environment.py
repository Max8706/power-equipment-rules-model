"""Phase 0 环境冒烟测试。

运行方式：
    pytest src/tests/test_environment.py -v
"""
import importlib
import subprocess
import sys


# ---------- Python 包导入检查 ----------

def test_owlready2():
    importlib.import_module("owlready2")


def test_rdflib():
    importlib.import_module("rdflib")


def test_pyshacl():
    from pyshacl import validate  # noqa: F401


def test_fastapi():
    importlib.import_module("fastapi")


def test_pydantic():
    importlib.import_module("pydantic")


def test_anthropic():
    importlib.import_module("anthropic")


def test_httpx():
    importlib.import_module("httpx")


def test_dotenv():
    importlib.import_module("dotenv")


# ---------- pyDatalog 检查 ----------

def test_pydatalog():
    """验证 pyDatalog 可正常执行 Datalog 规则推理。"""
    from pyDatalog import pyDatalog

    pyDatalog.clear()
    pyDatalog.load("""
        + parent('tom', 'bob')
        + parent('bob', 'ann')
        ancestor(X, Y) <= parent(X, Y)
        ancestor(X, Y) <= parent(X, Z) & ancestor(Z, Y)
    """)
    results = pyDatalog.ask("ancestor(X, 'ann')")
    assert results is not None, "pyDatalog 推理无结果"
    names = {row[0] for row in results.answers}
    assert "bob" in names and "tom" in names


# ---------- Schema 骨架文件可解析检查 ----------

def test_schema_four_dim_ext_parseable():
    from rdflib import Graph
    g = Graph()
    g.parse("schema/four_dim_ext.owl", format="turtle")
    # 骨架文件只有命名空间声明，至少有 1 个 triple（owl:Ontology 声明）
    assert len(g) >= 1


def test_schema_base_cim_parseable():
    from rdflib import Graph
    g = Graph()
    g.parse("schema/base_cim.ttl", format="turtle")
    # 当前为占位文件，无 triple 是正常的


def test_schema_core_relations_parseable():
    from rdflib import Graph
    g = Graph()
    g.parse("schema/core_relations.ttl", format="turtle")


# ---------- LLM 后端连通性（可选，网络依赖，ci 跳过）----------

def test_llm_backend_import():
    """仅验证 llm_client 模块可导入、BACKEND 变量已设置。"""
    import os
    sys.path.insert(0, ".")
    from src.pipeline.llm_client import BACKEND
    assert BACKEND in ("claude_code", "gemini", "opencode", "nvidia"), \
        f"Unknown LLM_BACKEND: {BACKEND}"
