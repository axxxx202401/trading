# Web 控制台

## 依赖

- Python：**必须**安装 Web 依赖（含 `ruamel.yaml`，用于配置读写）：
  ```bash
  /path/to/python3 -m pip install -r /Volumes/TRANSCEND/works/objects/py/trading/requirements-web.txt
  ```
  根目录 `requirements.txt` 已包含 `requirements-web.txt`；若曾只装过旧版「极简」依赖，请重装 `requirements-web.txt` 或 `requirements-dev.txt`。
- PostgreSQL：创建数据库（如 `trading`），连接串写入环境变量 `DATABASE_URL`
- Redis（可选）：`REDIS_URL`；不配则 Session 用进程内内存
- 前端构建：`cd frontend && npm install && npm run build`

## 环境变量

见 `/Volumes/TRANSCEND/works/objects/py/trading/web/.env.example`。

## 启动后端

仓库根目录推荐：

```bash
cd /Volumes/TRANSCEND/works/objects/py/trading
export DATABASE_URL="postgresql+psycopg2://..."
export WEB_PANEL_SECRET="你的密码"
bash scripts/start_web.sh
```

浏览器打开 `http://127.0.0.1:8765/`（需已执行 `npm run build` 生成 `frontend/dist`）。

## 开发模式（前后端分离）

终端 1：`uvicorn web.app:app --host 127.0.0.1 --port 8765`（注释掉 `app.py` 里对静态页的 `mount` 也可只跑 API，或保留 health）

终端 2：`cd frontend && npm run dev` → 打开 `http://127.0.0.1:5173`，Vite 已代理 `/api` 到 8765。

## API 文档

启动后访问 `http://127.0.0.1:8765/docs`（Swagger）。
