import re
from pathlib import Path
from typing import Optional, List, Tuple

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from hzgt import AutoConfig, get_server_urls


# ==================== 配置管理 ====================
class APPConfig(AutoConfig):
    """
    应用配置类
    """
    HTML_DIR: Path = Path('htmlsrc')  # HTML 文件根目录
    FILES_DIR: Path = Path('filesrc')  # 下载文件根目录
    TEMPLATES_DIR: Path = Path('templates')  # 模板与内置静态资源目录
    HTML_HOST: str = '0.0.0.0'     # 监听所有网络接口
    HTML_PORT: int = 8000          # 默认端口 8000


settings = APPConfig()  # 初始化配置实例
settings.HTML_DIR.mkdir(parents=True, exist_ok=True)  # 确保 HTML_DIR 目录存在
settings.FILES_DIR.mkdir(parents=True, exist_ok=True)  # 确保 FILES_DIR 目录存在
settings.TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)  # 确保 TEMPLATES_DIR 目录存在
(settings.TEMPLATES_DIR / "static").mkdir(parents=True, exist_ok=True)  # 确保静态资源目录存在
# 打印配置信息
print(f"工作目录: [{settings.HTML_DIR}]")
print(f"下载文件目录: [{settings.FILES_DIR}]")
print(f"模板目录: [{settings.TEMPLATES_DIR}]")


app = FastAPI(
    title="通用 HTML 部署服务",
    description="自动将路径映射到 .html 文件, 并提供路由文档. 支持目录浏览、编码自动检测和静态资源服务. ",
    version="1.0.0",
    docs_url=None,      # 禁用内置 /docs (改用本地静态资源的自定义 /docs, 避免国外 CDN)
    redoc_url=None,     # 禁用内置 /redoc
)

# 挂载内置静态资源 (templates/static), 供 index.html 与 /docs 引用本地 js/css
# 注册在 catch-all 之前, /static/* 由此挂载处理
app.mount("/static", StaticFiles(directory=settings.TEMPLATES_DIR / "static"), name="static")


# ==================== 辅助函数 ====================
def is_safe_path(path: Path, base_dir: Path) -> bool:
    """
    安全检查：验证目标路径是否在允许的基目录下, 防止目录遍历攻击
    
    Args:
        path: 待检查的目标路径
        base_dir: 允许的基目录
        
    Returns:
        bool: 如果路径在基目录内返回 True, 否则返回 False
        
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
        Optional[Path]: 如果只有一个 HTML 文件则返回其路径, 否则返回 None
        
    用途：当目录中只有一个 HTML 文件时, 直接访问该目录会自动打开此文件
    """
    html_files = list(directory.glob("*.html"))
    return html_files[0] if len(html_files) == 1 else None


def get_directory_listing(base_dir: Path, relative_path: Path = Path(".")) -> Tuple[List[str], List[str]]:
    """
    获取指定目录下的子文件夹和 HTML 文件列表(仅直接子项, 不递归)
    
    Args:
        base_dir: 基础目录路径
        relative_path: 相对于 base_dir 的子路径
        
    Returns:
        Tuple[List[str], List[str]]: (子文件夹名称列表, HTML 文件名列表), 均已排序
        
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
    3. 若未检测到, 返回默认值 'utf-8'
    
    Args:
        file_path: HTML 文件路径
        
    Returns:
        str: 检测到的字符编码名称(如 'utf-8', 'gbk', 'gb2312' 等)
        
    Note:
        仅读取文件前 2048 字节进行检测, 足以覆盖 <head> 部分
    """
    try:
        # 读取文件的前 2048 字节(足以包含 <head> 部分)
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
            r'<meta[^>]*http-equiv=["\']?Content-Type["\']?[^>]*content=["\']?[^;]*;\s*charset=([^"\'\s>]+)',
            text, re.IGNORECASE)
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
        自动检测文件编码并在响应头中设置, 确保浏览器正确渲染中文等特殊字符
    """
    encoding = detect_html_encoding(file_path)
    return FileResponse(file_path, media_type=f"text/html; charset={encoding}")


def format_file_size(size: int) -> str:
    """
    将字节数格式化为人类可读的文件大小字符串

    Args:
        size: 文件大小(字节数)

    Returns:
        str: 形如 '512 B'、'1.5 KB'、'2.3 MB' 的可读字符串

    Examples:
        >>> format_file_size(512)
        '512 B'
        >>> format_file_size(1536)
        '1.5 KB'
    """
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} {unit}"
        size /= 1024
    return f"{size:.1f} PB"


# ==================== 目录请求处理 ====================
def handle_directory_request(directory: Path, request: Request, relative_path: str = ""):
    """
    处理目录访问请求, 实现智能目录浏览功能
    
    处理逻辑(按优先级)：
    1. 存在 index.html → 直接返回该文件
    2. 只有一个 .html 文件 → 直接返回该文件
    3. 多个 .html 文件或无 HTML 文件 → 显示目录浏览页面(包含子文件夹和文件列表)
    
    Args:
        directory: 要处理的目录路径
        request: FastAPI 请求对象
        relative_path: 相对于 HTML_DIR 的路径字符串
        
    Returns:
        HTMLResponse | FileResponse: HTML 目录页面或文件响应
        
    Note:
        目录浏览页面会显示所有子文件夹和 HTML 文件, 方便用户导航
    """
    # 先检查 index.html 和 唯一 HTML 文件, 如果是直接返回文件, 则不需要显示列表
    index_path = directory / "index.html"
    if index_path.is_file() and is_safe_path(index_path, settings.HTML_DIR):
        return html_file_response(index_path)

    html_files = list(directory.glob("*.html"))
    if len(html_files) == 1:
        single_html = html_files[0]
        if is_safe_path(single_html, settings.HTML_DIR):
            return html_file_response(single_html)

    # 如果走到这里, 说明需要生成一个目录浏览页面
    # 获取子文件夹和 HTML 文件(用于展示)
    dirs = []
    files = []
    for item in directory.iterdir():
        if item.is_dir():
            # 仅展示包含 .html 文件的子文件夹(递归检查),
            # 隐藏纯资源目录(如 js/css/audios/image 等, 它们不含 html 页面, 无需导航)
            if any(item.rglob("*.html")):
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


def handle_files_directory_request(directory: Path, relative_path: str = ""):
    """
    处理 filesrc 目录浏览请求, 生成可下载文件列表页面

    展示当前目录下的子文件夹(可进入浏览)和文件(可点击下载).
    与 HTML 目录浏览不同, 此处文件链接指向 /files/ 路由, 触发下载而非在线预览.

    Args:
        directory: 要浏览的目录路径(FILES_DIR 下的实际路径)
        relative_path: 相对于 FILES_DIR 的路径字符串(用于构建链接和面包屑导航)

    Returns:
        HTMLResponse: 文件下载列表浏览页面
    """
    rel = relative_path.strip("/")
    # 当前目录对应的 URL 前缀: 根为 /files, 子目录为 /files/<rel>
    prefix = f"/files/{rel}" if rel else "/files"

    # 收集并分类目录项(仅直接子项, 不递归)
    dirs = []
    files = []
    try:
        for item in directory.iterdir():
            if item.is_dir():
                dirs.append(item.name)
            elif item.is_file():
                try:
                    size = item.stat().st_size
                except OSError:
                    size = 0
                files.append((item.name, size))
    except OSError:
        files = []

    dirs.sort()
    files.sort(key=lambda x: x[0])

    # 子文件夹链接(进入浏览, 末尾加 /)
    dir_links = "\n".join(
        f'<li>📁 <a href="{prefix}/{d}/">{d}/</a></li>' for d in dirs
    ) if dirs else "<li>暂无子文件夹</li>"

    # 文件链接(触发下载, 显示大小)
    file_links = "\n".join(
        f'<li>📄 <a href="{prefix}/{f}">{f}</a> <span class="size">{format_file_size(s)}</span></li>'
        for f, s in files
    ) if files else "<li>暂无文件</li>"

    # 返回上级目录链接
    if rel:
        parent_rel = str(Path(rel).parent)
        parent_url = "/files/" if parent_rel == "." else f"/files/{parent_rel}/"
        parent_link = f'<p><a href="{parent_url}">⬆ 返回上级目录</a></p>'
    else:
        parent_link = ""

    # 面包屑导航: filesrc / seg1 / seg2 ...
    crumb_parts = ['<a href="/files/">filesrc</a>']
    if rel:
        segments = rel.split("/")
        for i, seg in enumerate(segments):
            seg_url = "/files/" + "/".join(segments[:i + 1]) + "/"
            crumb_parts.append(f'<a href="{seg_url}">{seg}</a>')
    crumb = " / ".join(crumb_parts)

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>下载文件目录: /{rel or ''}</title>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
            body {{ font-family: system-ui, sans-serif; padding: 2rem; max-width: 900px; margin: 0 auto; }}
            h2 {{ color: #1e293b; }}
            h3 {{ color: #334155; }}
            ul {{ list-style: none; padding: 0; }}
            li {{ margin: 6px 0; padding: 6px 10px; border-radius: 6px; }}
            li:hover {{ background: #f1f5f9; }}
            a {{ color: #2563eb; text-decoration: none; }}
            a:hover {{ text-decoration: underline; }}
            .size {{ color: #64748b; font-size: 0.85em; margin-left: 8px; }}
            .path {{ background: #f1f5f9; padding: 1rem; border-radius: 8px; margin: 1rem 0; }}
            .crumb {{ color: #64748b; margin: 1rem 0; }}
            .section {{ margin: 2rem 0; }}
        </style>
    </head>
    <body>
        <h2>📂 下载文件目录: /{rel or ''}</h2>
        <div class="path">
            <strong>完整路径：</strong> <code>{directory.resolve()}</code>
        </div>
        <div class="crumb">📍 {crumb}</div>
        {parent_link}
        <div class="section">
            <h3>📁 子文件夹</h3>
            <ul>{dir_links}</ul>
        </div>
        <div class="section">
            <h3>📄 文件(点击下载)</h3>
            <ul>{file_links}</ul>
        </div>
        <p>
            <a href="/files/">📁 下载根目录</a> |
            <a href="/routes">📋 路由文档</a> |
            <a href="/">🏠 首页</a>
        </p>
    </body>
    </html>
    """
    return HTMLResponse(html_content)


# ==================== API 路由定义 ====================
@app.get("/")
async def serve_root():
    """
    根路由：返回 templates/index.html 导航主页

    HTML 内容与 main.py 逻辑分离, 统一维护在 templates/index.html 中.
    如需修改首页布局/样式, 直接编辑该文件即可, 无需改动 Python 代码.
    """
    return FileResponse(
        settings.TEMPLATES_DIR / "index.html",
        media_type="text/html; charset=utf-8",
    )


@app.get("/docs")
async def serve_docs():
    """
    API 文档路由：返回 templates/docs.html (Swagger UI)

    使用本地下载的 swagger-ui 静态资源 (templates/static/...), 不依赖国外 CDN,
    确保国内可稳定访问. OpenAPI 规范由 FastAPI 默认提供的 /openapi.json 暴露.
    """
    return FileResponse(
        settings.TEMPLATES_DIR / "docs.html",
        media_type="text/html; charset=utf-8",
    )


@app.get("/routes", response_class=HTMLResponse)
async def list_routes(request: Request):
    """
    路由文档页面：展示所有可用的 HTML 文件路由映射
    
    功能：
    - 递归扫描 HTML_DIR 下所有 .html 文件
    - 生成 URL 路径到文件路径的映射表
    - 展示所有子文件夹(可作为独立项目访问)
    - 特殊处理 index.html 的路由显示
    
    Args:
        request: FastAPI 请求对象, 用于获取基础 URL
        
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
                link_url = "/"
            else:
                dir_route = "/" + str(rel_path.parent).replace("\\", "/")
                if dir_route == "/.":
                    dir_route = "/"
                route_display = f"{dir_route} (或 {route_path})"
                link_url = dir_route
        else:
            route_display = route_path
            link_url = route_path

        html_files.append((route_display, link_url, str(rel_path)))

    html_files.sort(key=lambda x: x[0])
    folders = sorted(folders)

    # 递归收集 FILES_DIR 下所有可下载文件(任意类型, 非目录)
    download_files = []
    for file_path in settings.FILES_DIR.rglob("*"):
        if not file_path.is_file():
            continue
        if not is_safe_path(file_path, settings.FILES_DIR):
            continue
        rel_path = file_path.relative_to(settings.FILES_DIR)
        route_path = "/files/" + str(rel_path).replace("\\", "/")
        download_files.append((route_path, route_path, str(rel_path).replace("\\", "/")))

    download_files.sort(key=lambda x: x[0])

    # 构建表格行(访问路径为可点击超链接, 跳转到对应路由)
    rows = "\n".join(
        f'<tr><td><a href="{link}"><code>{route}</code></a></td><td>{file}</td></tr>'
        for route, link, file in html_files
    )

    # 构建下载文件表格行(访问路径为可点击超链接, 点击触发下载)
    download_rows = "\n".join(
        f'<tr><td><a href="{link}"><code>{route}</code></a></td><td>{file}</td></tr>'
        for route, link, file in download_files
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
            td a code {{ cursor: pointer; transition: background 0.15s; }}
            td a:hover code {{ background: #dbeafe; }}
            td a:hover {{ text-decoration: none; }}
        </style>
    </head>
    <body>
        <h1>📄 路由映射文档</h1>
        <div class="info">
            <strong>HTML 目录：</strong> <code>{settings.HTML_DIR.resolve()}</code><br>
            <strong>下载文件目录：</strong> <code>{settings.FILES_DIR.resolve()}</code><br>
            <strong>服务地址：</strong> <code>{base_url}</code>
        </div>

        <h2>📂 子文件夹(项目)</h2>
        <ul>{folder_links}</ul>

        <h2>📑 HTML 文件映射</h2>
        <table>
            <thead><tr><th>访问路径</th><th>对应文件</th></tr></thead>
            <tbody>
                {rows if rows else '<tr><td colspan="2" style="text-align:center;">暂无 .html 文件</td></tr>'}
            </tbody>
        </table>

        <h2>📥 下载文件映射</h2>
        <table>
            <thead><tr><th>访问路径</th><th>对应文件</th></tr></thead>
            <tbody>
                {download_rows if download_rows else '<tr><td colspan="2" style="text-align:center;">暂无下载文件</td></tr>'}
            </tbody>
        </table>
        <p>
            <a href="/">← 返回首页</a> | 
            <a href="/routes">🔄 刷新</a>
        </p>
        <hr>
        <p style="color:#64748b;">
            💡 每个子文件夹都是独立的静态项目, 支持相对路径引用 CSS/JS/图片. <br>
            🌐 <a href="/htmls/"><code>/htmls/</code></a> 是 HTML 服务的显式入口, 等价于根路径(如 <code>/htmls/about</code> ≡ <code>/about</code>). <br>
            💾 <a href="/files/"><code>/files/</code></a> 路由下的文件以附件形式下载(强制下载, 非在线预览). <br>
            📚 <a href="/docs"><code>/docs</code></a> 是 Swagger UI 接口文档(使用本地静态资源).
        </p>
    </body>
    </html>
    """
    return HTMLResponse(html_content)


@app.get("/files")
@app.get("/files/{file_path:path}")
async def serve_file(file_path: str = ""):
    """
    文件下载与目录浏览路由：处理 FILES_DIR 下的所有请求

    处理流程：
    1. 将 URL 路径映射到 FILES_DIR 下的实际路径
    2. 安全检查：防止目录遍历攻击
    3. 若为目录：返回文件列表浏览页(子文件夹可进入, 文件可下载)
    4. 若为文件：返回强制下载响应(Content-Disposition: attachment)
    5. 路径不存在：返回 404

    Note:
        同时注册 /files 和 /files/{file_path:path} 两个路径, 因为 {param:path}
        不会匹配无尾斜杠的 /files (会被 catch-all 路由拦截).

    Args:
        file_path: 文件/目录在 FILES_DIR 下的相对路径(不含前导 /, 根目录为空)

    Returns:
        FileResponse | HTMLResponse: 文件下载响应或目录浏览页面

    Raises:
        HTTPException:
            - 403: 路径安全检查失败(目录遍历攻击)
            - 404: 路径不存在

    Examples:
        GET /files                 → filesrc 根目录浏览
        GET /files/                → filesrc 根目录浏览
        GET /files/docs            → filesrc/docs 目录浏览
        GET /files/report.pdf      → filesrc/report.pdf 下载
        GET /files/docs/manual.docx→ filesrc/docs/manual.docx 下载
    """
    target_path = settings.FILES_DIR / file_path

    # 安全检查：防止目录遍历攻击(如 ../../etc/passwd)
    if not is_safe_path(target_path, settings.FILES_DIR):
        raise HTTPException(status_code=403, detail="非法访问路径")

    # 目录：返回文件列表浏览页(支持导航与下载)
    if target_path.is_dir():
        return handle_files_directory_request(target_path, file_path)

    # 文件：返回强制下载响应
    if target_path.is_file():
        # 传入 filename 参数会自动设置 Content-Disposition: attachment, 强制浏览器下载
        return FileResponse(
            target_path,
            filename=target_path.name,
            media_type="application/octet-stream",
        )

    # 路径不存在
    raise HTTPException(status_code=404, detail="文件不存在")


def serve_html_resource(path: str, request: Request):
    """
    HTML 资源服务核心逻辑：将路径映射到 HTML_DIR 下的资源并返回响应

    处理流程(按优先级)：
    1. 精确文件匹配：路径对应实际文件(含 .css/.js/.png 等), 直接返回
    2. 目录处理：路径是目录, 调用 handle_directory_request 展示目录内容
    3. HTML 后缀补全：尝试添加 .html 后缀(如 /about → about.html)
    4. 404：资源不存在

    被根路由 /、显式前缀路由 /htmls 以及 catch-all /{path:path} 共同复用,
    避免逻辑重复。

    Args:
        path: 相对于 HTML_DIR 的路径字符串(不含前导 /, 根为空)
        request: FastAPI 请求对象

    Returns:
        FileResponse | HTMLResponse: 文件内容或目录页面

    Raises:
        HTTPException:
            - 403: 路径安全检查失败(目录遍历攻击)
            - 404: 资源不存在
    """
    target_path = settings.HTML_DIR / path

    # 安全检查：防止目录遍历攻击(如 ../../../etc/passwd)
    if not is_safe_path(target_path, settings.HTML_DIR):
        raise HTTPException(status_code=403, detail="非法访问路径")

    # 1. 精确文件存在(包括 .css/.js 等), 直接返回
    if target_path.is_file():
        if target_path.suffix.lower() == ".html":
            return html_file_response(target_path)
        return FileResponse(target_path)

    # 2. 目录存在, 则展示目录内容或 index.html
    if target_path.is_dir():
        return handle_directory_request(target_path, request, path)

    # 3. 尝试添加 .html 后缀(用于 /about 映射到 about.html)
    html_path = target_path.with_suffix(".html")
    if html_path.is_file() and is_safe_path(html_path, settings.HTML_DIR):
        return html_file_response(html_path)

    # 4. 资源不存在, 返回 404(不返回 HTML 错误页, 避免污染非 HTML 请求)
    raise HTTPException(status_code=404)


@app.get("/htmls")
@app.get("/htmls/{path:path}")
async def serve_htmls(request: Request, path: str = ""):
    """
    HTML 资源浏览路由(显式前缀入口)：提供 /htmls 命名空间访问 HTML_DIR

    与 /files 对称：/files 浏览下载 filesrc, /htmls 浏览查看 htmlsrc。
    行为等价于根路径：/htmls ≡ /, /htmls/about ≡ /about。

    Note:
        同时注册 /htmls 和 /htmls/{path:path}, 因为 {param:path} 不会匹配
        无尾斜杠的 /htmls (会被 catch-all 路由拦截)。

    Args:
        request: FastAPI 请求对象
        path: 相对于 HTML_DIR 的路径(不含前导 /, 根为空)

    Returns:
        FileResponse | HTMLResponse: 文件内容或目录浏览页面

    Examples:
        GET /htmls          → htmlsrc 根目录浏览
        GET /htmls/about    → htmlsrc/about.html
        GET /htmls/docs/    → htmlsrc/docs/ 目录浏览
        GET /htmls/style.css→ htmlsrc/style.css (静态资源)
    """
    return serve_html_resource(path, request)


@app.get("/{path:path}")
async def serve_path(path: str, request: Request):
    """
    动态路由处理器(catch-all)：处理所有未匹配的 URL 路径

    直接访问 HTML_DIR 下的资源, 逻辑复用 serve_html_resource。

    Args:
        path: URL 路径字符串(不含前导 /)
        request: FastAPI 请求对象

    Returns:
        FileResponse | HTMLResponse: 文件内容或目录页面

    Raises:
        HTTPException:
            - 403: 路径安全检查失败(目录遍历攻击)
            - 404: 资源不存在

    Examples:
        GET /about       → html/about.html
        GET /docs/api    → html/docs/api.html
        GET /project/    → html/project/ 目录浏览
        GET /style.css   → html/style.css (静态资源)
    """
    return serve_html_resource(path, request)


# ==================== 应用启动入口 ====================
if __name__ == "__main__":
    """
    主程序入口：启动 FastAPI HTTP 服务器
    
    启动流程：
    1. 打印所有可访问的服务地址(通过 hzgt.get_server_urls 获取)
    2. 使用 uvicorn 启动 ASGI 服务器
    
    配置来源：
    - host 和 port 从 settings 配置中读取
    - 可通过 .env 文件或环境变量覆盖默认值
    
    Usage:
        python main.py
    """
    # 打印服务访问地址
    for i in get_server_urls(settings.HTML_HOST, settings.HTML_PORT):
        print(f"HTML 服务已启动, 可访问地址：{i}")

    # 启动 Uvicorn ASGI 服务器
    uvicorn.run(
        app,
        host=settings.HTML_HOST,
        port=settings.HTML_PORT,
    )
