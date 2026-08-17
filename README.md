# 通用 HTML 部署服务

一个基于 FastAPI 构建的轻量级 HTML 静态文件部署服务，提供智能路径映射、目录浏览和自动编码检测功能。

## ✨ 主要特性

- 🚀 **智能路径映射**：自动将 URL 路径映射到对应的 HTML 文件
- 📂 **目录浏览**：支持文件夹导航和文件列表展示
- 🔤 **编码自动检测**：智能识别 UTF-8、GBK、GB2312 等编码格式
- 📋 **路由文档**：自动生成完整的路由映射文档（访问 `/routes`）
- 📁 **多项目支持**：子文件夹可作为独立的静态项目运行
- 🔒 **安全防护**：路径安全校验，防止目录遍历攻击

## 📦 快速开始

### 安装依赖

```bash
pip install fastapi uvicorn hzgt
```

### 运行服务

1. 将 HTML 文件放入 `HTML_DIR/` 目录
2. 启动服务：
```bash
python main.py
```

3. 访问 http://localhost:8000

## 📖 使用说明

### URL 映射规则

| URL 路径        | 映射文件                          | 说明              |
|---------------|-------------------------------|-----------------|
| `/about`      | `HTML_DIR/about.html`         | 自动添加 .html 后缀   |
| `/docs/guide` | `HTML_DIR/docs/guide.html`    | 支持多级目录          |
| `/project/`   | `HTML_DIR/project/index.html` | 优先查找 index.html |
| `/single/`    | `HTML_DIR/single/page.html`   | 唯一 HTML 文件自动打开  |

### 目录处理逻辑

当访问一个目录时，系统按以下优先级处理：

1. **存在 `index.html`** → 直接返回该文件
2. **只有一个 `.html` 文件** → 直接返回该文件
3. **多个或无 HTML 文件** → 显示目录浏览页面

### 特殊路由

- **`/`** - 首页（根目录浏览或 index.html）
- **`/routes`** - 查看所有可用的路由映射文档

## ⚙️ 配置说明

### 环境变量配置

创建 `.env` 文件或设置环境变量：

```env
HTML_DIR=html          # HTML 文件目录（默认: html）
HTML_HOST=0.0.0.0      # 监听地址（默认: 0.0.0.0）
HTML_PORT=8000         # 监听端口（默认: 8000）
```

### 配置项说明

| 配置项         | 类型   | 默认值       | 说明          |
|-------------|------|-----------|-------------|
| `HTML_DIR`  | Path | `html`    | HTML 文件存放目录 |
| `HTML_HOST` | str  | `0.0.0.0` | 服务器监听地址     |
| `HTML_PORT` | int  | `8000`    | 服务器监听端口     |

## 🏗️ 项目结构

```
ufastapi/
├── main.py              # 主程序文件
├── .env                 # 配置文件（可选）
├── HTML_DIR/                # HTML 文件目录
│   ├── index.html       # 首页文件
│   ├── about.html       # 关于页面
│   ├── docs/            # 文档子目录
│   │   └── guide.html
│   └── project/         # 独立项目目录
│       ├── index.html
│       ├── style.css
│       └── script.js
└── requirements.txt     # 依赖列表（如需）
```

## 💡 使用示例

### 示例 1：简单单页应用

```
HTML_DIR/
└── index.html
```

访问 `http://localhost:8000` 直接显示首页。

### 示例 2：多页面网站

```
HTML_DIR/
├── index.html
├── about.html
├── contact.html
└── products.html
```

- 访问 `/` → 显示 `index.html`
- 访问 `/about` → 显示 `about.html`
- 访问 `/contact` → 显示 `contact.html`
- 访问 `/routes` → 查看所有页面列表

### 示例 3：多项目部署

```
HTML_DIR/
├── project-a/
│   ├── index.html
│   ├── css/style.css
│   └── js/app.js
└── project-b/
    ├── index.html
    └── assets/logo.png
```

- 访问 `/project-a/` → 显示项目 A 首页
- 访问 `/project-b/` → 显示项目 B 首页
- 每个项目独立运行，支持相对路径引用资源

### 示例 4：带文档的网站

```
HTML_DIR/
├── index.html
├── docs/
│   ├── index.html
│   ├── installation.html
│   └── api-reference.html
└── blog/
    ├── index.html
    └── first-post.html
```

- 访问 `/docs/` → 显示文档首页
- 访问 `/docs/installation` → 显示安装文档
- 访问 `/blog/first-post` → 显示博客文章

## 🔧 高级功能

### 编码自动检测

系统会自动检测 HTML 文件的字符编码，支持：

- UTF-8（默认）
- GBK / GB2312
- Latin-1

检测顺序：
1. `<meta charset="...">` 标签
2. `<meta http-equiv="Content-Type">` 标签
3. 尝试常见编码解码
4. 默认使用 UTF-8

### 路径安全保护

系统内置路径安全检查，防止目录遍历攻击
