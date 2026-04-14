import re
from pathlib import Path
from typing import Optional, List, Tuple

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from hzgt import AutoConfig, get_server_urls


# ==================== 配置管理 ====================
class APPConfig(AutoConfig):
    """
    应用配置类
    """
    HTML_DIR: Path = Path('html')  # HTML 文件根目录
    HTML_HOST: str = '0.0.0.0'     # 监听所有网络接口
    HTML_PORT: int = 8000          # 默认端口 8000


settings = APPConfig()  # 初始化配置实例
settings.HTML_DIR.mkdir(parents=True, exist_ok=True)  # 确保 HTML_DIR 目录存在
# 打印配置信息
print(f"工作目录: [{settings.HTML_DIR}]")


app = FastAPI(
    title="通用 HTML 部署服务",
    description="自动将路径映射到 .html 文件，并提供路由文档。支持目录浏览、编码自动检测和静态资源服务。",
    version="1.0.0"
)


# ==================== 辅助函数 ====================
def is_safe_path(path: Path, base_dir: Path) -> bool:
    """
    安全检查：验证目标路径是否在允许的基目录下，防止目录遍历攻击
    
    Args:
        path: 待检查的目标路径
        base_dir: 允许的基目录
        
    Returns:
        bool: 如果路径在基目录内返回 True，否则返回 False
        
    Examples:
        >>> is_safe_path(Path("html/index.html"), Path("html"))
        True
        >>> is_safe_path(Path("../etc/passwd"), Path("html"))
        False
    """
    try:
        resolved = path.resolve()
        base_resolved = base_dir.resolve()
        if hasattr(resolved, "is_relative_to"):
            return resolved.is_relative_to(base_resolved)
        else:
            return base_resolved in resolved.parents or resolved == base_resolved
    except Exception:
        return False


def find_single_html_file(directory: Path) -> Optional[Path]:
    """
    查找目录中是否仅包含一个 HTML 文件
    
    Args:
        directory: 要搜索的目录路径
        
    Returns:
        Optional[Path]: 如果只有一个 HTML 文件则返回其路径，否则返回 None
        
    用途：当目录中只有一个 HTML 文件时，直接访问该目录会自动打开此文件
    """
    html_files = list(directory.glob("*.html"))
    return html_files[0] if len(html_files) == 1 else None


def get_directory_listing(base_dir: Path, relative_path: Path = Path(".")) -> Tuple[List[str], List[str]]:
    """
    获取指定目录下的子文件夹和 HTML 文件列表（仅直接子项，不递归）
    
    Args:
        base_dir: 基础目录路径
        relative_path: 相对于 base_dir 的子路径
        
    Returns:
        Tuple[List[str], List[str]]: (子文件夹名称列表, HTML 文件名列表)，均已排序
        
    Note:
        HTML 文件名不包含 .html 扩展名
    """
    target = base_dir / relative_path
    if not target.is_dir():
        return [], []

    dirs = []
    htmls = []
    for item in target.iterdir():
        if item.is_dir():
            dirs.append(item.name)
        elif item.suffix == ".html":
            htmls.append(item.stem)
    return sorted(dirs), sorted(htmls)


def detect_html_encoding(file_path: Path) -> str:
    """
    智能检测 HTML 文件的字符编码
    
    检测优先级：
    1. 从 <meta charset="..."> 标签中提取
    2. 从 <meta http-equiv="Content-Type" content="...; charset=..."> 中提取
    3. 若未检测到，返回默认值 'utf-8'
    
    Args:
        file_path: HTML 文件路径
        
    Returns:
        str: 检测到的字符编码名称（如 'utf-8', 'gbk', 'gb2312' 等）
        
    Note:
        仅读取文件前 2048 字节进行检测，足以覆盖 <head> 部分
    """
    try:
        # 读取文件的前 2048 字节（足以包含 <head> 部分）
        with open(file_path, 'rb') as f:
            raw = f.read(2048)

        # 尝试用常见编码解码为文本
        text = ""
        for enc in ['utf-8', 'gbk', 'gb2312', 'latin-1']:
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            return 'utf-8'  # 全部失败则默认 utf-8

        # 正则匹配 charset
        # 方式1：<meta charset="xxx">
        match = re.search(r'<meta[^>]*charset=["\']?([^"\'\s>]+)', text, re.IGNORECASE)
        if match:
            return match.group(1)

        # 方式2：<meta http-equiv="Content-Type" content="text/html; charset=xxx">
        match = re.search(
            r'<meta[^>]*http-equiv=["\']?Content-Type["\']?[^>]*content=["\']?[^;]*;\s*charset=([^"\'\s>]+)', text,
            re.IGNORECASE)
        if match:
            return match.group(1)

    except Exception:
        pass

    return 'utf-8'


def html_file_response(file_path: Path):
    """
    创建带有正确 Content-Type 和 charset 的 HTML 文件响应
    
    Args:
        file_path: HTML 文件路径
        
    Returns:
        FileResponse: 配置了正确编码的 HTTP 响应对象
        
    Note:
        自动检测文件编码并在响应头中设置，确保浏览器正确渲染中文等特殊字符
    """
    encoding = detect_html_encoding(file_path)
    return FileResponse(file_path, media_type=f"text/html; charset={encoding}")


# ==================== 目录请求处理 ====================
def handle_directory_request(directory: Path, request: Request, relative_path: str = ""):
    """
    处理目录访问请求，实现智能目录浏览功能
    
    处理逻辑（按优先级）：
    1. 存在 index.html → 直接返回该文件
    2. 只有一个 .html 文件 → 直接返回该文件
    3. 多个 .html 文件或无 HTML 文件 → 显示目录浏览页面（包含子文件夹和文件列表）
    
    Args:
        directory: 要处理的目录路径
        request: FastAPI 请求对象
        relative_path: 相对于 HTML_DIR 的路径字符串
        
    Returns:
        HTMLResponse | FileResponse: HTML 目录页面或文件响应
        
    Note:
        目录浏览页面会显示所有子文件夹和 HTML 文件，方便用户导航
    """
    # 先检查 index.html 和 唯一 HTML 文件，如果是直接返回文件，则不需要显示列表
    index_path = directory / "index.html"
    if index_path.is_file() and is_safe_path(index_path, settings.HTML_DIR):
        return html_file_response(index_path)

    html_files = list(directory.glob("*.html"))
    if len(html_files) == 1:
        single_html = html_files[0]
        if is_safe_path(single_html, settings.HTML_DIR):
            return html_file_response(single_html)

    # 如果走到这里，说明需要生成一个目录浏览页面
    # 获取子文件夹和 HTML 文件（用于展示）
    dirs = []
    files = []
    for item in directory.iterdir():
        if item.is_dir():
            dirs.append(item.name)
        elif item.suffix == ".html":
            files.append(item.stem)

    dirs.sort()
    files.sort()

    base_path = ("/" + relative_path).rstrip("/") if relative_path else ""

    # 构建 HTML 内容
    dir_links = "\n".join(
        f'<li>📁 <a href="{base_path}/{d}/">{d}/</a></li>' for d in dirs
    ) if dirs else "<li>暂无子文件夹</li>"

    file_links = "\n".join(
        f'<li><a href="{base_path}/{f}">{f}.html</a></li>' for f in files
    ) if files else "<li>暂无 HTML 文件</li>"

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>目录: /{relative_path or ''}</title>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
            body {{ font-family: system-ui, sans-serif; padding: 2rem; max-width: 800px; margin: 0 auto; }}
            h2 {{ color: #1e293b; }}
            ul {{ list-style: none; padding: 0; }}
            li {{ margin: 8px 0; }}
            a {{ color: #2563eb; text-decoration: none; }}
            a:hover {{ text-decoration: underline; }}
            .path {{ background: #f1f5f9; padding: 1rem; border-radius: 8px; margin: 1rem 0; }}
            .section {{ margin: 2rem 0; }}
        </style>
    </head>
    <body>
        <h2>📂 目录: /{relative_path or ''}</h2>
        <div class="path">
            <strong>完整路径：</strong> <code>{directory.resolve()}</code>
        </div>

        <div class="section">
            <h3>📁 子文件夹</h3>
            <ul>{dir_links}</ul>
        </div>

        <div class="section">
            <h3>📄 HTML 文件</h3>
            <ul>{file_links}</ul>
        </div>

        <p>
            <a href="/">← 返回首页</a> | 
            <a href="/routes">📋 路由文档</a>
        </p>
    </body>
    </html>
    """
    return HTMLResponse(html_content)

# ==================== API 路由定义 ====================

@app.get("/", response_class=HTMLResponse)
async def serve_root(request: Request):
    """
    根路由：处理首页访问请求
    
    根据 html/ 目录内容智能返回：
    - 存在 index.html 或唯一 HTML 文件时直接返回
    - 否则显示根目录浏览页面
    
    Args:
        request: FastAPI 请求对象
        
    Returns:
        HTMLResponse: 首页内容或目录浏览页面
    """
    return handle_directory_request(settings.HTML_DIR, request, relative_path="")


@app.get("/routes", response_class=HTMLResponse)
async def list_routes(request: Request):
    """
    路由文档页面：展示所有可用的 HTML 文件路由映射
    
    功能：
    - 递归扫描 HTML_DIR 下所有 .html 文件
    - 生成 URL 路径到文件路径的映射表
    - 展示所有子文件夹（可作为独立项目访问）
    - 特殊处理 index.html 的路由显示
    
    Args:
        request: FastAPI 请求对象，用于获取基础 URL
        
    Returns:
        HTMLResponse: 格式化的路由文档 HTML 页面
        
    Example:
        访问 http://localhost:8000/routes 查看完整路由文档
    """
    base_url = str(request.base_url).rstrip("/")

    # 递归收集所有 .html 文件和文件夹
    html_files = []
    folders = set()

    for file_path in settings.HTML_DIR.rglob("*.html"):
        if not is_safe_path(file_path, settings.HTML_DIR):
            continue
        rel_path = file_path.relative_to(settings.HTML_DIR)
        route_path = "/" + str(rel_path.with_suffix("")).replace("\\", "/")

        # 记录父文件夹
        if rel_path.parent != Path("."):
            folders.add(str(rel_path.parent).replace("\\", "/"))

        if rel_path.name == "index.html":
            if route_path == "/index":
                route_display = "/ (或 /index)"
            else:
                dir_route = "/" + str(rel_path.parent).replace("\\", "/")
                if dir_route == "/.":
                    dir_route = "/"
                route_display = f"{dir_route} (或 {route_path})"
        else:
            route_display = route_path

        html_files.append((route_display, str(rel_path)))

    html_files.sort(key=lambda x: x[0])
    folders = sorted(folders)

    # 构建表格行
    rows = "\n".join(
        f'<tr><td><code>{route}</code></td><td>{file}</td></tr>'
        for route, file in html_files
    )

    # 文件夹链接
    folder_links = "\n".join(
        f'<li>📁 <a href="/{f}/">{f}/</a></li>' for f in folders
    ) if folders else "<li>暂无子文件夹</li>"

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>路由文档 · HTML 部署服务</title>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
            body {{ font-family: system-ui, sans-serif; margin: 2rem; }}
            table {{ border-collapse: collapse; width: 100%; margin: 1.5rem 0; }}
            th, td {{ padding: 12px; border-bottom: 1px solid #e2e8f0; text-align: left; }}
            th {{ background: #f8fafc; }}
            code {{ background: #eef2ff; padding: 3px 8px; border-radius: 6px; }}
            .info {{ background: #f0f9ff; padding: 1rem; border-radius: 8px; border-left: 4px solid #0ea5e9; }}
            a {{ color: #2563eb; text-decoration: none; }}
        </style>
    </head>
    <body>
        <h1>📄 路由映射文档</h1>
        <div class="info">
            <strong>HTML 目录：</strong> <code>{settings.HTML_DIR.resolve()}</code><br>
            <strong>服务地址：</strong> <code>{base_url}</code>
        </div>

        <h2>📂 子文件夹（项目）</h2>
        <ul>{folder_links}</ul>

        <h2>📑 HTML 文件映射</h2>
        <table>
            <thead><tr><th>访问路径</th><th>对应文件</th></tr></thead>
            <tbody>
                {rows if rows else '<tr><td colspan="2" style="text-align:center;">暂无 .html 文件</td></tr>'}
            </tbody>
        </table>
        <p>
            <a href="/">← 返回首页</a> | 
            <a href="/routes">🔄 刷新</a>
        </p>
        <hr>
        <p style="color:#64748b;">
            💡 每个子文件夹都是独立的静态项目，支持相对路径引用 CSS/JS/图片。
        </p>
    </body>
    </html>
    """
    return HTMLResponse(html_content)


@app.get("/{path:path}")
async def serve_path(path: str, request: Request):
    """
    动态路由处理器：处理所有未匹配的 URL 路径
    
    处理流程（按优先级）：
    1. 精确文件匹配：如果路径对应实际文件（包括 .css/.js/.png 等），直接返回
    2. 目录处理：如果路径是目录，调用 handle_directory_request
    3. HTML 后缀补全：尝试添加 .html 后缀（如 /about → about.html）
    4. 404 错误：资源不存在时返回空白 404（避免污染非 HTML 请求）
    
    Args:
        path: URL 路径字符串（不含前导 /）
        request: FastAPI 请求对象
        
    Returns:
        FileResponse | HTMLResponse | HTTPException: 文件内容、目录页面或 404 错误
        
    Raises:
        HTTPException: 
            - 403: 路径安全检查失败（目录遍历攻击）
            - 404: 资源不存在
            
    Examples:
        GET /about       → html/about.html
        GET /docs/api    → html/docs/api.html
        GET /project/    → html/project/ 目录浏览
        GET /style.css   → html/style.css (静态资源)
    """
    target_path = settings.HTML_DIR / path

    # 安全检查：防止目录遍历攻击（如 ../../../etc/passwd）
    if not is_safe_path(target_path, settings.HTML_DIR):
        raise HTTPException(status_code=403, detail="非法访问路径")

    # 1. 精确文件存在（包括 .css/.js 等），直接返回
    if target_path.is_file():
        if target_path.suffix.lower() == ".html":
            return html_file_response(target_path)
        return FileResponse(target_path)

    # 2. 目录存在，则展示目录内容或 index.html
    if target_path.is_dir():
        return handle_directory_request(target_path, request, path)

    # 3. 尝试添加 .html 后缀（用于 /about 映射到 about.html）
    html_path = target_path.with_suffix(".html")
    if html_path.is_file() and is_safe_path(html_path, settings.HTML_DIR):
        return html_file_response(html_path)

    # 4. 资源不存在，返回空白 404（不返回 HTML 错误页，避免污染非 HTML 请求）
    return HTTPException(status_code=404)


# ==================== 应用启动入口 ====================
if __name__ == "__main__":
    """
    主程序入口：启动 FastAPI HTTP 服务器
    
    启动流程：
    1. 打印所有可访问的服务地址（通过 hzgt.get_server_urls 获取）
    2. 使用 uvicorn 启动 ASGI 服务器
    
    配置来源：
    - host 和 port 从 settings 配置中读取
    - 可通过 .env 文件或环境变量覆盖默认值
    
    Usage:
        python main.py
    """
    # 打印服务访问地址
    for i in get_server_urls(settings.HTML_HOST, settings.HTML_PORT):
        print(f"HTML 服务已启动，可访问地址：{i}")

    # 启动 Uvicorn ASGI 服务器
    uvicorn.run(
        app,
        host=settings.HTML_HOST,
        port=settings.HTML_PORT,
    )
