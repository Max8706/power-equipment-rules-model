import os
import subprocess
from dotenv import load_dotenv

load_dotenv()

BACKEND = os.getenv("LLM_BACKEND", "claude_code")


def call_llm(system: str, user: str, max_tokens: int = 4096) -> str:
    if BACKEND == "claude_code":
        return _call_claude_code(system, user)
    elif BACKEND == "gemini":
        return _call_gemini(system, user)
    elif BACKEND == "opencode":
        return _call_opencode(system, user, max_tokens)
    raise ValueError(f"Unknown LLM_BACKEND: {BACKEND!r}. Choose: claude_code | gemini | opencode")


def _call_claude_code(system: str, user: str) -> str:
    """Claude Code Pro 订阅 — 调用本机 claude CLI，无需 ANTHROPIC_API_KEY。"""
    prompt = f"System: {system}\n\nUser: {user}"
    result = subprocess.run(
        ["claude", "-p", prompt, "--output-format", "text"],
        capture_output=True, text=True, check=True, encoding="utf-8",
    )
    return result.stdout.strip()


def _call_gemini(system: str, user: str) -> str:
    """Gemini 订阅 — 调用本机 gemini CLI，认证由 CLI 自动处理。"""
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-pro")
    prompt = f"{system}\n\n{user}"
    result = subprocess.run(
        ["gemini", "-m", model, prompt],
        capture_output=True, text=True, check=True, encoding="utf-8",
    )
    return result.stdout.strip()


def _call_opencode(system: str, user: str, max_tokens: int) -> str:
    """OpenCode 免费模型（默认 MiniMax 2.5）— OpenAI Chat Completions 兼容接口。"""
    import httpx

    model = os.getenv("OPENCODE_MODEL", "minimax/MiniMax-Text-01")
    api_key = os.getenv("OPENCODE_API_KEY", "")
    if not api_key:
        raise EnvironmentError("OPENCODE_API_KEY not set. Check your .env file.")

    resp = httpx.post(
        "https://api.opencode.ai/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "content-type": "application/json"},
        json={
            "model": model,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        },
        timeout=120,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]
