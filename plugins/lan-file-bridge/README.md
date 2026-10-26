# LAN File Bridge

## 双机使用与完整传输

建议 Python 3.12+。在有文件的 Windows 机器上设置令牌并启动；目录必须存在：

```powershell
$env:LFB_TOKEN = "两台机器共用的长随机令牌"
python server.py --host 0.0.0.0 --root project=C:\work\project
```

Mac 使用 `export LFB_TOKEN='相同令牌'`，执行 `python3 server.py --host 0.0.0.0 --root "project=$HOME/work/project"`。双向读取时两台机器各启动一个服务，只指定各自要共享的目录。

在另一台机器设置相同 LFB_TOKEN 后，按实际局域网 IP 使用：

```powershell
python client.py --url http://192.168.1.20:8765 health
python client.py --url http://192.168.1.20:8765 roots
python client.py --url http://192.168.1.20:8765 list project src --recursive
python client.py --url http://192.168.1.20:8765 read project README.md
python client.py --url http://192.168.1.20:8765 fetch project "资料.zip" --output .\资料.zip
```

Mac 使用 python3 和实际安装路径。`fetch` 按块下载到指定本地路径，完整后才发布并返回字节数和本地 SHA-256；默认拒绝覆盖，`--overwrite` 才替换已有本地文件。失败不留下目标半文件。本地摘要不是服务端签名或快照一致性的证明。

目录每页最多 2000 项，响应给出 `truncated` / `next_offset`，使用 `list --offset` 继续。文本按字节分页，`read --offset` / `--limit` 指定范围，服务单次默认最多 2 MiB。搜索最多 100 处匹配、每文件扫描前 256 KiB，跳过非 UTF-8 内容。PDF、图片、压缩包下载后可交给 AI 客户端自己的阅读工具，本服务不负责 OCR 或解包。MCP 内嵌 `download_file` 限 8 MiB，大文件用 `client.py fetch`。

## 注册到 Codex / Claude

AI 所在电脑注册本地 stdio 适配器；LAN HTTP 地址不是直接的 MCP HTTP endpoint。在 Windows 设置好 LFB_TOKEN 后，按实际 IP 和路径执行：

```powershell
codex mcp add lan-mac --env "LFB_TOKEN=$env:LFB_TOKEN" -- python F:\AI\newP\plugins\lan-file-bridge\mcp_remote.py --url http://192.168.1.20:8765
claude mcp add --env "LFB_TOKEN=$env:LFB_TOKEN" --transport stdio lan-mac -- python F:\AI\newP\plugins\lan-file-bridge\mcp_remote.py --url http://192.168.1.20:8765
```

macOS 将 python 改为 python3、路径改为实际安装目录、环境变量改为 `"LFB_TOKEN=$LFB_TOKEN"`，连接 Windows 地址时可命名为 lan-windows。这些命令写客户端 MCP 配置，令牌会进入该配置。用 `codex mcp list` / `claude mcp list` 检查注册，已有主会话按客户端方式重载 MCP 或开新主会话。

注册参数依据：[OpenAI 官方 MCP 配置](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)、[Claude 官方 MCP 配置](https://code.claude.com/docs/en/mcp)。

## 已验证与边界

列表、搜索、读取都检查原始路径与真实路径，并一致拦截大小写不同的敏感名称；拒绝绝对路径、盘符、UNC、ADS 和越界链接，不递归链接目录或 junction。某些合法源文件名含 token/secret 等可能被保守过滤，可用脱敏的专用共享目录。

HTTP 令牌用于鉴权，不提供传输加密，需要加密可部署 HTTPS 反向代理。共享目录应由可信用户维护；路径校验不声称隔离恶意本机用户在读取期间替换文件或链接的竞态。服务无上传、远端覆盖或删除 API。

已验证 HTTP/stdio MCP、中文文件名、超过 8 MiB 的完整传输、2003 文件分页和 Windows junction 越界拒绝。macOS 与真实双机 LAN 尚待设备实测，详见[验收记录](../../VERIFICATION.md)。以下保留基本 HTTP 使用参考。

This is a read-only file bridge for Windows and macOS. The server and the stdio MCP adapter use only the Python standard library, so the same commands work in Windows Terminal/PowerShell and macOS Terminal/zsh/bash. The server exposes only roots supplied on the command line; Codex or Claude can browse, search, read, and download project files on the other machine.

## Start the server

Windows PowerShell:

```powershell
python server.py --host 0.0.0.0 --port 8765 --token "use-a-long-random-token" --root project="C:\work\my-project"
```

macOS:

```bash
python3 server.py --host 0.0.0.0 --port 8765 --token "use-a-long-random-token" --root project="$HOME/work/my-project"
```

The LAN address is `http://<server-lan-ip>:8765`. A LAN bind without a token is rejected. Run the server on both machines if the AI should see both local and remote roots, and register one stdio adapter per server.

## MCP adapter

On the machine running Codex/Claude:

```bash
python3 /absolute/path/plugins/lan-file-bridge/mcp_remote.py \
  --url http://192.168.1.20:8765 \
  --token use-a-long-random-token
```

On Windows use `python` and the same arguments:

```powershell
python F:\AI\newP\plugins\lan-file-bridge\mcp_remote.py --url http://192.168.1.20:8765 --token use-a-long-random-token
```

Register the command as a stdio MCP server in the AI client. Tools are `list_roots`, `list_directory`, `get_file_info`, `read_text_file`, `search_files`, and `download_file`.

## HTTP endpoints

```text
GET /health
GET /api/v1/roots
GET /api/v1/list?root=project&path=src&recursive=1
GET /api/v1/read?root=project&path=README.md&limit=200000
GET /api/v1/search?root=project&q=FastAPI&pattern=*.py
GET /api/v1/download?root=project&path=assets/logo.png
```

Use `Authorization: Bearer <token>` or `X-LFB-Token: <token>`.

## Security boundary

Paths are resolved relative to a configured root. Absolute paths, `..`, escaping symlinks, `.env`, private keys, and common secret/token/password files are rejected by default. The service has no delete, overwrite, or upload API. For a file that is intentionally shareable but matches a sensitive pattern, copy a redacted version into a dedicated project-sharing directory.
