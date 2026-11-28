# 部署指南 · GitHub Actions → GHCR → 服务器（仅后端）

> 本仓库（后端）的每个 `master` push 会由 GitHub Actions 自动：
> 构建后端镜像 → 推 GHCR → scp `docker-compose.yml` 到服务器 → `docker compose pull && up -d`。
>
> 前端不在此流水线内（另行托管/部署）。

```
后端仓库 push ──► Actions ──► build 镜像 ──► push ghcr.io ──► 服务器 docker compose pull && up -d
                  └── scp docker-compose.yml ──► 服务器
```

---

## 1. 一次性准备

### 1.1 推送本仓库到 GitHub

```bash
git remote add origin https://github.com/BestGuo2020/lianhua-mahjong-backend.git
git push -u origin master
```

> 后端是独立仓库（根仓库 `.gitignore` 忽略 `/backend/`，前端仓不含后端代码，互不影响）。

### 1.2 服务器准备

```bash
# Docker 安装（Debian/Ubuntu 示例，或按你的发行版）
curl -fsSL https://get.docker.com | sh
sudo systemctl enable --now docker
docker compose version        # 需要 docker compose v2 插件

# 部署目录（workflow 会在此目录放 compose 文件）
sudo mkdir -p /opt/python-project/lianhua-mahjong-backend
cd /opt/python-project/lianhua-mahjong-backend
# 运行时配置：docker-compose.yml 会从同目录的 .env 加载数据库/LLM 等变量。
# 按需填写完整配置；例如走 PostgreSQL 时至少设置：
echo 'PG_PASSWORD=你的密码' > .env
# 启用 WakuDemo 登录时，再按 docs/wakudemo-oauth.md 填写全部 WAKUDEMO_* 配置；
# Client ID、回调地址必须使用平台审核通过的精确值，绝不配置密码。
# TTS 使用 config/tts.yml，并通过其中的 credential_file 引用 config/secrets/。
mkdir -p config/secrets
cp config/tts.example.yml config/tts.yml
# 填入 config/secrets/火山apikey.txt 和 百度api-key.txt；这些文件都不要提交到 Git。
```

### 1.3 GHCR 包可见性

镜像默认 **private**，服务器拉取需登录。二选一：

- **简单（推荐）**：GitHub 网页 → 包 `lianhua-mahjong-backend` 的
  Settings → `Change visibility` → 设为 **Public**（服务器免登录 pull）。
- 或保持 private：服务器上 `docker login ghcr.io -u BestGuo2020 -p <PAT>`（PAT 需 `read:packages`）。

> 包只有在镜像首次推送后才会出现，所以先推一次再改可见性。

### 1.4 配置 Secrets

GitHub → 本仓库 → Settings → Secrets and variables → Actions → New repository secret：

| Secret | 值 |
|---|---|
| `SSH_HOST` | 服务器 IP 或域名 |
| `SSH_USER` | SSH 用户名（如 `ubuntu` / `root`） |
| `SSH_KEY` | 服务器的 SSH **私钥**（`cat ~/.ssh/id_ed25519` 内容） |
| （可选）`SSH_PORT` | 非 22 端口时填写（workflow 默认 22） |

> GHCR 推送不需要额外 secret，workflow 用内置 `GITHUB_TOKEN`。

### 1.5 首次部署

```bash
git add -A && git commit -m "ci: deploy backend" && git push
```

去 GitHub → Actions 页看构建是否全绿；绿了即部署完成。

## 2. 日常更新

改完代码后照常 `git add -A && git commit -m "..." && git push`，镜像自动重建并滚动部署。

## 3. 查看 / 回滚

```bash
ssh 服务器
cd /opt/python-project/lianhua-mahjong-backend
docker compose -f docker-compose.yml ps                       # 运行状态
docker compose -f docker-compose.yml logs -f --tail=100       # 日志
# 回滚：把 compose 里 image 的 tag 从 latest 改回 sha-<commit>，再 pull && up
```

当前生产 TTS 配置需独立保留和挂载，更新前执行配置/真实合成检查。
缺失配置导致的 `LOCAL_TTS_UNAVAILABLE` 恢复步骤与验收记录见
[2026-11-02 TTS 恢复记录](docs/tts-recovery-2026-11-02.md)。

## 4. 前端如何连后端

每个玩法按 `rulesetId` 独立计算房间名额，默认各 4 间；`ROOM_MAX` 调整的是**每个玩法**的上限。
`lotus-classic`、`lotus-legacy`、`lotus-blood-flow`、`yaotong` 互不占用名额，
同一玩法的东风/半庄、庄数和新手/老手模式共用该玩法的名额。
大厅查询剩余房间时须传入当前玩法，例如 `GET /api/rooms/meta?rulesetId=yaotong`；
响应的 `active`、`max` 只描述该玩法。省略参数时默认 `lotus-classic`，与建房默认值一致。

后端监听 `0.0.0.0:8000`（REST + WebSocket）。前端构建时设 `VITE_API_BASE` 指向本服务器，
例如 `VITE_API_BASE=https://你的域名`。幺筒前端生产默认指向共用后端 `https://www.bestguo.top:58000`。
后端 credentialed CORS 只允许 `app/main.py`
列出的来源和 `WAKUDEMO_FRONTEND_URL` / `WAKUDEMO_FRONTEND_URLS` 的精确 origin；其他生产域名必须显式加入
白名单，不能使用 `*`。
若服务器 8000 端口不直接对公网开放，可前置 Nginx / EdgeOne 反代 `/api` 与 `/ws`。
WakuDemo 跨站 Cookie 在部分浏览器会受第三方 Cookie 策略影响，生产优先让前端通过同站
网关反代 `/api/login`；入口和回调必须使用相同浏览器主机，不能只反代入口却回调原 API 域名。
旧站和幺筒新站共用后端/原回调时，按 `docs/wakudemo-oauth.md` 的多站配置章节设置两个返回地址。
登录限流依赖真实客户端 IP：反代应覆盖（而非追加）转发头，并把代理的精确 IP/CIDR
配置到 Uvicorn `FORWARDED_ALLOW_IPS`。无法可靠恢复客户端 IP 时，应在网关限流并设置
`WAKUDEMO_LOGIN_RATE_LIMIT_PER_MINUTE=0`，不要盲目信任 `*`。

### BiliToy 好友房

在后端运行环境配置 `BILITOY_SESSION_SECRET`（至少 32 字节的随机值，可用
`python -c "import secrets; print(secrets.token_urlsafe(48))"` 生成），并通过
`BILITOY_ORIGINS` 设置作品运行页面的精确 Origin。默认是 `https://www.bilibilitoy.com`。
密钥仅放在后端，所有用于同一套房间服务的实例使用同一个值。留空会关闭游客入口。

反向代理需将 `/api/bilitoy/session`、`/api/rooms` 和 `/ws/room/` 转发至同一个后端，
并保留 WebSocket Upgrade 与原始 Origin。上线时可在网关对游客会话与建房入口按来源 IP 限流。
Toy 端使用 `pnpm build:bilitoy` 生成 `dist-bilitoy/`，`VITE_API_BASE` 继续指定 HTTPS 后端。

先在测试 Toy 中用 App 实测页面 Origin、建房、入座、WSS 和断线恢复。
本地跨域联调时，将开发前端的精确 Origin 加入 `BILITOY_ORIGINS`，让
`VITE_API_BASE` 直接指向不同端口的后端，以保留浏览器的跨域 Origin 头。

### 单机 LLM 透传通道（无 CORS 的供应商）

单机的大模型是**浏览器直连供应商**，而千问 Token Plan / Coding Plan 端点对预检
（OPTIONS + Origin）直接 401、不带任何 `Access-Control-*` 头（2026-09-18 实测），
网页无法直连，因此后端提供白名单透传：
`POST /api/llm/relay/<upstream>/chat/completions`（实现见 `app/api/llm_relay.py`）。

- 上游白名单在服务端：`LLM_RELAY_UPSTREAMS`（缺省含 `token-plan`）。客户端只能传 id，
  **不能传 URL**，避免本端点变成 SSRF 跳板。
- Key 由浏览器自带并原样透传给上游：服务端不保存、不写日志、不回显。
- 前端 AI 设置里的「千问 Token Plan（经网关）」预置已指向该通道；玩家需要自己填
  `sk-sp-` 开头的 Token Plan Key（套餐凭证与按量付费 `sk-` Key 不可混用）。
- **反代这条路由必须关闭响应缓冲**（Nginx/OpenResty 加 `proxy_buffering off;`，
  实现已回 `X-Accel-Buffering: no`）：否则 SSE 会被攒到结束才吐，前端 40s 决策预算
  全被代理吃掉，表现为「决策超时」。
- 单 IP 每分钟上限由 `LLM_RELAY_RATE_LIMIT_PER_MINUTE` 控制（缺省 600）。

### 联机 GPT 入口（EdgeOne）

经典、翻精、血流和幺筒的联机 GPT 席位共用 `relay_gpt`。新加坡云函数、服务器鉴权和切换配置见
[EdgeOne GPT 入口部署说明](deploy/edgeone-gpt-gateway/README.md)。

## 5. 已知边界

- 服务器必须能访问 `ghcr.io`（国内服务器可考虑给 `ghcr.io` 配加速，或改推腾讯云 TCR）。
- 镜像 `:latest` 随每次 push 被覆盖；`sha-<commit>` tag 保留历史，可据此回滚。
- 若用 PostgreSQL：`PG_HOST/PG_PORT/PG_USER/PG_DATABASE` 可在服务器 `.env` 里覆盖（默认指向 Supabase pooler）。
