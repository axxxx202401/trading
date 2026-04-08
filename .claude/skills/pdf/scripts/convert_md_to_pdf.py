#!/usr/bin/env python3
"""
Markdown to PDF Converter

将 Markdown 文档转换为精美的 PDF 文件，完整支持：
- 中文字体
- 表格
- 代码块
- 引用块
- 列表

依赖: pip install markdown weasyprint

使用方式:
    python convert_md_to_pdf.py input.md                    # 输出 input.pdf
    python convert_md_to_pdf.py input.md output.pdf         # 指定输出文件
    python convert_md_to_pdf.py *.md                        # 批量转换
    python convert_md_to_pdf.py dir/                        # 转换目录下所有 .md 文件
"""

import markdown
from weasyprint import HTML
import os
import sys
import glob
from pathlib import Path


# 默认 CSS 样式 - 专业排版，支持中文
DEFAULT_CSS = '''
@page {
    size: A4;
    margin: 2cm;
}
body {
    font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", sans-serif;
    line-height: 1.8;
    font-size: 11pt;
    color: #333;
}
h1 { 
    color: #1a5f7a; 
    border-bottom: 3px solid #1a5f7a; 
    padding-bottom: 10px;
    font-size: 24pt;
    margin-top: 30px;
}
h2 { 
    color: #2d7d9a; 
    margin-top: 25px;
    font-size: 18pt;
    border-bottom: 1px solid #ddd;
    padding-bottom: 5px;
}
h3 { 
    color: #3d9dba;
    font-size: 14pt;
    margin-top: 20px;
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
    padding: 8px 10px;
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
}
code {
    background-color: #f4f4f4;
    padding: 2px 6px;
    border-radius: 3px;
    font-family: "SF Mono", "Monaco", "Consolas", monospace;
    font-size: 9pt;
}
pre {
    background-color: #2d2d2d;
    color: #f8f8f2;
    padding: 15px;
    border-radius: 5px;
    overflow-x: auto;
    font-size: 9pt;
    line-height: 1.4;
}
pre code { 
    background: none; 
    color: inherit; 
    padding: 0;
}
hr {
    border: none;
    border-top: 2px solid #ddd;
    margin: 30px 0;
}
ul, ol {
    margin: 10px 0;
    padding-left: 25px;
}
li {
    margin: 5px 0;
}
p {
    margin: 10px 0;
}
strong {
    color: #1a5f7a;
}
'''


def md_to_pdf(md_file: str, pdf_file: str = None, css_style: str = None) -> str:
    """
    Convert a Markdown file to PDF.
    
    Args:
        md_file: Path to input Markdown file
        pdf_file: Path to output PDF file (optional, defaults to same name with .pdf)
        css_style: Custom CSS string (optional, uses DEFAULT_CSS if not provided)
    
    Returns:
        Path to the generated PDF file
    """
    # Determine output path
    if pdf_file is None:
        pdf_file = str(Path(md_file).with_suffix('.pdf'))
    
    # Read Markdown content
    with open(md_file, 'r', encoding='utf-8') as f:
        md_content = f.read()
    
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
    
    return pdf_file


def batch_convert(paths: list, output_dir: str = None) -> list:
    """
    Batch convert multiple Markdown files to PDF.
    
    Args:
        paths: List of file paths or glob patterns
        output_dir: Optional output directory for all PDFs
    
    Returns:
        List of generated PDF file paths
    """
    results = []
    md_files = []
    
    for path in paths:
        if os.path.isdir(path):
            # Convert all .md files in directory
            md_files.extend(glob.glob(os.path.join(path, '*.md')))
        elif '*' in path:
            # Glob pattern
            md_files.extend(glob.glob(path))
        elif path.endswith('.md') and os.path.isfile(path):
            md_files.append(path)
    
    for md_file in md_files:
        try:
            if output_dir:
                pdf_name = Path(md_file).stem + '.pdf'
                pdf_file = os.path.join(output_dir, pdf_name)
            else:
                pdf_file = None
            
            result = md_to_pdf(md_file, pdf_file)
            results.append(result)
            print(f"✅ 已生成: {result}")
        except Exception as e:
            print(f"❌ 转换失败: {md_file} - {e}")
    
    return results


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    
    args = sys.argv[1:]
    
    # Check for output directory flag
    output_dir = None
    if '-o' in args:
        idx = args.index('-o')
        if idx + 1 < len(args):
            output_dir = args[idx + 1]
            args = args[:idx] + args[idx+2:]
            os.makedirs(output_dir, exist_ok=True)
    
    print("=" * 50)
    print("Markdown to PDF Converter")
    print("=" * 50)
    
    results = batch_convert(args, output_dir)
    
    print("\n" + "=" * 50)
    print(f"转换完成! 共生成 {len(results)} 个 PDF 文件")
    print("=" * 50)


if __name__ == "__main__":
    main()
