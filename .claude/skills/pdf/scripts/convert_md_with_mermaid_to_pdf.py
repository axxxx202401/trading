#!/usr/bin/env python3
"""
Markdown to PDF Converter with Mermaid Support

将 Markdown 文档转换为 PDF 文件，支持 Mermaid 流程图渲染：
- 中文字体完整支持
- 表格、代码块、引用块
- Mermaid 流程图/时序图/架构图 → 自动渲染为图片嵌入PDF

依赖: 
    pip install markdown weasyprint
    npm install -g @mermaid-js/mermaid-cli  (或使用 npx)

使用方式:
    python convert_md_with_mermaid_to_pdf.py input.md                    # 输出 input.pdf
    python convert_md_with_mermaid_to_pdf.py input.md output.pdf         # 指定输出文件
    python convert_md_with_mermaid_to_pdf.py input.md --keep-images      # 保留生成的流程图图片
"""

import markdown
from weasyprint import HTML
import os
import sys
import re
import base64
import subprocess
import tempfile
import shutil
from pathlib import Path


# 默认 CSS 样式 - 专业排版，支持中文
DEFAULT_CSS = '''
@page {
    size: A4;
    margin: 1.5cm;
}
body {
    font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", sans-serif;
    line-height: 1.8;
    font-size: 11pt;
    color: #333;
    max-width: 900px;
    margin: 0 auto;
}
h1 { 
    color: #1a5f7a; 
    border-bottom: 3px solid #1a5f7a; 
    padding-bottom: 10px;
    font-size: 22pt;
    margin-top: 0;
}
h2 { 
    color: #2d7d9a; 
    margin-top: 25px;
    font-size: 16pt;
    border-bottom: 1px solid #ddd;
    padding-bottom: 5px;
    page-break-after: avoid;
}
h3 { 
    color: #3d9dba;
    font-size: 13pt;
    margin-top: 20px;
    page-break-after: avoid;
}
h4 {
    color: #4dadca;
    font-size: 12pt;
}
table {
    border-collapse: collapse;
    width: 100%;
    margin: 15px 0;
    font-size: 10pt;
}
th, td {
    border: 1px solid #bbb;
    padding: 6px 8px;
    text-align: left;
}
th { 
    background-color: #1a5f7a; 
    color: white; 
    font-weight: bold;
}
tr:nth-child(even) { 
    background-color: #f5f5f5; 
}
blockquote {
    border-left: 4px solid #1a5f7a;
    margin: 15px 0;
    padding: 10px 20px;
    background-color: #f0f7fa;
    font-style: italic;
    font-size: 10pt;
}
code {
    background-color: #f4f4f4;
    padding: 1px 4px;
    border-radius: 3px;
    font-family: "SF Mono", "Monaco", "Consolas", monospace;
    font-size: 9pt;
}
pre {
    background-color: #2d2d2d;
    color: #f8f8f2;
    padding: 12px;
    border-radius: 5px;
    overflow-x: auto;
    font-size: 9pt;
    line-height: 1.4;
    white-space: pre-wrap;
    word-wrap: break-word;
    page-break-inside: avoid;
}
pre code { 
    background: none; 
    color: inherit; 
    padding: 0;
}
hr {
    border: none;
    border-top: 2px solid #ddd;
    margin: 25px 0;
}
ul, ol {
    margin: 10px 0;
    padding-left: 25px;
}
li {
    margin: 5px 0;
}
p {
    margin: 8px 0;
}
strong {
    color: #1a5f7a;
}
img {
    max-width: 100%;
    display: block;
    margin: 15px auto;
    page-break-inside: avoid;
}
.mermaid-diagram {
    text-align: center;
    margin: 20px 0;
    page-break-inside: avoid;
}
'''


def check_mermaid_cli():
    """检查 mermaid-cli 是否可用"""
    # 尝试直接调用 mmdc
    try:
        result = subprocess.run(['mmdc', '--version'], capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            return 'mmdc'
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    
    # 尝试通过 npx 调用
    try:
        result = subprocess.run(
            ['npx', '--yes', '@mermaid-js/mermaid-cli', '--version'],
            capture_output=True, text=True, timeout=60
        )
        if result.returncode == 0:
            return 'npx'
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    
    return None


def render_mermaid_to_png(mermaid_code: str, output_path: str, mermaid_cli: str, width: int = 1200):
    """
    将 Mermaid 代码渲染为 PNG 图片
    
    Args:
        mermaid_code: Mermaid 语法代码
        output_path: 输出 PNG 文件路径
        mermaid_cli: mermaid-cli 调用方式 ('mmdc' 或 'npx')
        width: 图片宽度
    
    Returns:
        bool: 是否成功
    """
    # 创建临时 mmd 文件
    with tempfile.NamedTemporaryFile(mode='w', suffix='.mmd', delete=False, encoding='utf-8') as f:
        f.write(mermaid_code)
        mmd_file = f.name
    
    try:
        if mermaid_cli == 'mmdc':
            cmd = ['mmdc', '-i', mmd_file, '-o', output_path, '-b', 'transparent', '-w', str(width)]
        else:
            cmd = ['npx', '--yes', '@mermaid-js/mermaid-cli', '-i', mmd_file, '-o', output_path, '-b', 'transparent', '-w', str(width)]
        
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        
        if result.returncode == 0 and os.path.exists(output_path):
            return True
        else:
            print(f"⚠️ Mermaid 渲染警告: {result.stderr}")
            return False
    except subprocess.TimeoutExpired:
        print("⚠️ Mermaid 渲染超时")
        return False
    except Exception as e:
        print(f"⚠️ Mermaid 渲染错误: {e}")
        return False
    finally:
        # 清理临时文件
        if os.path.exists(mmd_file):
            os.remove(mmd_file)


def get_base64_image(path: str) -> str:
    """将图片转换为 base64 字符串"""
    with open(path, 'rb') as f:
        return base64.b64encode(f.read()).decode('utf-8')


def process_mermaid_blocks(md_content: str, temp_dir: str, mermaid_cli: str) -> str:
    """
    处理 Markdown 中的 Mermaid 代码块，将其渲染为图片并嵌入
    
    Args:
        md_content: Markdown 内容
        temp_dir: 临时目录用于存放渲染的图片
        mermaid_cli: mermaid-cli 调用方式
    
    Returns:
        处理后的 Markdown 内容（Mermaid 代码块已替换为 base64 图片）
    """
    # 匹配 ```mermaid ... ``` 代码块
    pattern = r'```mermaid\n(.*?)```'
    
    matches = list(re.finditer(pattern, md_content, flags=re.DOTALL))
    
    if not matches:
        return md_content
    
    print(f"📊 发现 {len(matches)} 个 Mermaid 流程图，正在渲染...")
    
    # 从后往前替换，避免位置偏移问题
    for i, match in enumerate(reversed(matches)):
        idx = len(matches) - 1 - i
        mermaid_code = match.group(1).strip()
        png_path = os.path.join(temp_dir, f'mermaid_{idx}.png')
        
        # 根据图表类型设置不同宽度
        width = 800 if 'flowchart' in mermaid_code.lower() else 1200
        
        if render_mermaid_to_png(mermaid_code, png_path, mermaid_cli, width):
            # 转换为 base64 并替换
            b64 = get_base64_image(png_path)
            img_tag = f'<div class="mermaid-diagram"><img src="data:image/png;base64,{b64}" alt="流程图"></div>'
            md_content = md_content[:match.start()] + img_tag + md_content[match.end():]
            print(f"  ✅ 流程图 {idx + 1} 渲染成功")
        else:
            # 渲染失败，保留原始代码块
            print(f"  ⚠️ 流程图 {idx + 1} 渲染失败，保留代码块")
    
    return md_content


def md_to_pdf_with_mermaid(md_file: str, pdf_file: str = None, css_style: str = None, keep_images: bool = False) -> str:
    """
    Convert a Markdown file with Mermaid diagrams to PDF.
    
    Args:
        md_file: Path to input Markdown file
        pdf_file: Path to output PDF file (optional, defaults to same name with .pdf)
        css_style: Custom CSS string (optional, uses DEFAULT_CSS if not provided)
        keep_images: Whether to keep the rendered Mermaid images
    
    Returns:
        Path to the generated PDF file
    """
    # Determine output path
    if pdf_file is None:
        pdf_file = str(Path(md_file).with_suffix('.pdf'))
    
    # Check mermaid-cli availability
    mermaid_cli = check_mermaid_cli()
    
    # Read Markdown content
    with open(md_file, 'r', encoding='utf-8') as f:
        md_content = f.read()
    
    # Create temp directory for mermaid images
    temp_dir = tempfile.mkdtemp(prefix='mermaid_')
    
    try:
        # Process Mermaid blocks if mermaid-cli is available
        if mermaid_cli:
            md_content = process_mermaid_blocks(md_content, temp_dir, mermaid_cli)
        else:
            # Check if there are mermaid blocks
            if '```mermaid' in md_content:
                print("⚠️ 检测到 Mermaid 流程图，但未找到 mermaid-cli")
                print("   请安装: npm install -g @mermaid-js/mermaid-cli")
                print("   或者通过 npx 自动安装（首次较慢）")
                print("   流程图将以代码块形式显示")
        
        # Convert to HTML with extensions
        html_content = markdown.markdown(
            md_content, 
            extensions=['tables', 'fenced_code', 'toc', 'nl2br']
        )
        
        # Use provided CSS or default
        css = css_style if css_style else DEFAULT_CSS
        
        # Build full HTML document
        full_html = f'''
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <style>{css}</style>
        </head>
        <body>{html_content}</body>
        </html>
        '''
        
        # Generate PDF
        HTML(string=full_html).write_pdf(pdf_file)
        
        print(f"\n✅ PDF 生成成功: {pdf_file}")
        
        # Optionally keep images
        if keep_images and os.listdir(temp_dir):
            images_dir = str(Path(pdf_file).with_suffix('')) + '_images'
            shutil.copytree(temp_dir, images_dir, dirs_exist_ok=True)
            print(f"📁 流程图图片已保存: {images_dir}")
        
        return pdf_file
        
    finally:
        # Clean up temp directory
        if not keep_images:
            shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    
    args = sys.argv[1:]
    
    # Parse arguments
    keep_images = '--keep-images' in args
    if keep_images:
        args.remove('--keep-images')
    
    md_file = args[0]
    pdf_file = args[1] if len(args) > 1 else None
    
    if not os.path.exists(md_file):
        print(f"❌ 文件不存在: {md_file}")
        sys.exit(1)
    
    print("=" * 50)
    print("Markdown to PDF Converter (with Mermaid Support)")
    print("=" * 50)
    print(f"📄 输入文件: {md_file}")
    
    result = md_to_pdf_with_mermaid(md_file, pdf_file, keep_images=keep_images)
    
    print("=" * 50)


if __name__ == "__main__":
    main()
