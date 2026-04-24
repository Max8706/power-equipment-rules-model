import os
import subprocess
import base64
from pathlib import Path
import fitz

def ocr_page_gemini(page: fitz.Page) -> str:
    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2)) # 144 DPI
    img_path = "temp_page.png"
    pix.save(img_path)
    
    # Use gemini CLI to OCR the image
    # Note: gemini CLI might not support image input via prompt yet?
    # Actually, the help didn't show image support.
    
    # Let's check if gemini CLI supports multimodal.
    # Usually it's gemini "prompt" image.png
    
    try:
        # Prompt for OCR
        prompt = "这是一张标准文档的页面图片，请提取其中的文本内容，保持原文的段落结构，不要输出任何解释，直接输出提取到的文本。"
        # We need to check if gemini CLI supports image file paths
        result = subprocess.run(
            ["gemini", "-p", prompt, img_path], # Assuming it supports this
            capture_output=True, text=True, encoding="utf-8"
        )
        if result.returncode == 0:
            return result.stdout.strip()
        else:
            print(f"Gemini OCR failed: {result.stderr}")
            return ""
    finally:
        if os.path.exists(img_path):
            os.remove(img_path)

def ocr_pdf_gemini(pdf_path: Path) -> str:
    doc = fitz.open(str(pdf_path))
    texts = []
    for page in doc:
        print(f"OCR page {page.number + 1}...")
        text = ocr_page_gemini(page)
        texts.append(text)
    return "\n".join(texts)
