# WebLauncher

用 **Python 标准库**实现的轻量级应用运行时与仓库客户端：一个 `app.json` 协议，即可对任意语言的应用（Python / C/C++ / Web / 前后端分离）做部署、安装、升级和启动。

**核心特性：**

- 🖥️ 仿移动端桌面 UI（分页桌面 / Dock / 最近任务 / 手机适配）
- 🏪 应用商店（安装 / 升级 / 卸载，按分组组织）
- 🧩 依赖自愈（缺什么补什么，用户无需手动 pip）
- 📦 离线优先（runtime + wheels 自动部署，无 Python 环境的机器也能跑）
- 🔄 Launcher 自更新（源码版 zip OTA / 打包版 exe OTA）

## 快速开始

```powershell
# 仓库根目录运行（需 Python 3.10+）
python launcher.py
```

桌面地址 <http://127.0.0.1:8000/>。默认**只监听本机**；如需局域网访问，把 `config.json` 的 `launcher.host` 改为 `0.0.0.0` 并自行评估风险（当前 API 无用户认证，建议套反向代理鉴权）。

`config.json` 是**本机配置**：首次运行自动生成，只放在程序所在目录，不随源码包/exe 发布，OTA 更新也不会上传或覆盖它。里面可以放仓库地址、认证、私有分组口令 `store_codes`、UI 设置和用户布局——这些都属于当前电脑，不会同步到别的机器。

打包桌面程序：

```powershell
python tools/package.py    # PyInstaller 构建 launcher.exe
```

打包产物**不含** `config.json`；exe 首次运行时会在自身目录自动生成一份干净的默认配置。版本号、发布时间和更新说明来自构建元数据 `launcher/_version.py`（由 `publish.py` 生成并烘焙进 exe），不写在 `config.json` 里。

## 常用命令速查

| 场景 | 命令 |
|---|---|
| 发布单个应用 | `python publish.py apps/user/hello` |
| 试打包（不上传） | `python publish.py apps/user/hello --dry-run` |
| 发布全部应用 | `python publish.py --all` |
| 发布指定分组 | `python publish.py --group etws` |
| 发布 Launcher（构建+上传） | `python publish.py --launcher` |
| 发布 Launcher（只构建） | `python publish.py --launcher --dry-run` |
| 发布 Launcher（版本+1 并写更新说明） | `python publish.py --launcher --changelog "说明"`（写入 `launcher/_version.py`，不动 `config.json`） |
| 清理远端失效索引条目 | `python publish.py --sync` |
| 分组转私有（生成口令） | `python publish.py --gen-code etws x08` |
| 轮换分组口令（旧口令失效） | `python publish.py --gen-code etws` |
| 分组转回公开 | `python publish.py --public etws` |
| 列出可发布应用 | `python publish.py --list` |
| 重建 runtime / wheels | `python tools/bootstrap.py` |

## 文档导航

完整说明书在 Launcher 桌面里的 **说明书中心（md-viewer）** 阅读，源文件位于 `apps/system/md-viewer/docs/`：

| 文档 | 内容 |
|---|---|
| [00-项目说明书](apps/system/md-viewer/docs/00-项目说明书.md) | 总览、界面截图、仓库地址 |
| [01-快速开始](apps/system/md-viewer/docs/01-快速开始.md) | 环境要求、首次启动 |
| [02-项目架构](apps/system/md-viewer/docs/02-项目架构.md) | 模块划分与数据流 |
| [03-应用接入](apps/system/md-viewer/docs/03-应用接入.md) | app.json 全字段、图标规则、应用开发 |
| [04-进程管理](apps/system/md-viewer/docs/04-进程管理.md) | 端口分配、进程守护、日志轮转 |
| [05-发布与仓库](apps/system/md-viewer/docs/05-发布与仓库.md) | publish.py 全流程、standalone、源码保护 |
| [06-HTTP-API](apps/system/md-viewer/docs/06-HTTP-API.md) | 全部 API 端点 |
| [07-核心流程动画演示](apps/system/md-viewer/docs/07-核心流程动画演示.html) | 发布 / 启动 / OTA 三大流程动画 |
| [07-自更新与部署](apps/system/md-viewer/docs/07-自更新与部署.md) | 双模式 OTA、安全与嵌入式部署 |
| [08-界面与交互](apps/system/md-viewer/docs/08-界面与交互.md) | 桌面、Dock、布局与主题 |
| [09-嵌入式资源优化](apps/system/md-viewer/docs/09-嵌入式资源优化.md) | 低配设备优化与配置加载位置 |

其他：[应用接入指南](apps/README.md) · [Repo 服务器部署](doc/REPO服务器端-部署.md) · [WebView 安装](doc/WebView安装.md)

## 仓库结构

```text
web-launcher/
├── launcher/                # 核心包（HTTP 服务、应用注册、进程管理、OTA…）
├── apps/system/             # 系统应用（商店、设置、说明书中心、日志查看器…）
├── apps/user/               # 用户示例应用
├── publish.py               # 应用与 Launcher 发布工具
├── tools/                   # 构建、runtime、wheels、图标等工具箱脚本
├── config.json              # 本机配置（自动生成，不入库、不随包分发）
├── launcher/_version.py     # 构建元数据（由 publish.py 生成，不入库）
└── launcher.spec            # PyInstaller 构建配置
```

业务应用源码位于独立仓库 `web-launcher-apps`（game / general / ros 等分组）。

## 其他说明

- 桌面窗口模式需要 pywebview + WebView2；缺失时自动回退纯 HTTP 模式。
- 桌面支持 **4 种布局**（九宫格 / 列表 / 侧边栏 / 磁贴）× **6 种主题**，在设置里切换；新增主题只需在 `launcher/templates/themes/` 加文件并在 `launcher/frontend.py` 注册。
- `runtime/`、`wheels/`、`dist/`、构建缓存和日志不属于源码提交内容；`config.json` 与 `launcher/_version.py` 由本机/构建流程生成，也不入库。

## License

MIT
