# 小荷助手 · 验收记录与交付边界

## 复现

在安装好 Python 3.12 的干净环境中运行：

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pip check
.venv/bin/python -m pytest -q
```

Linux / Python 3.12 干净环境结果：**38 项通过**，另有 **5 个子用例通过**；依赖完整性检查通过。Chromium 实际点击了 **12 个功能页面 × 2 种窗口宽度**，并完成工作空间创建、无资料问答、导入、带引用报告、审批和下载。没有捕获到页面 JavaScript 错误。

可选浏览器复测（需下载 Playwright 的 Chromium；机器已有 Chromium 可通过 `CHROMIUM_BIN` 指定）：

```bash
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python scripts/browser_smoke.py
```

还可以运行完整浏览器验收（包含国内中文内容搜索、多轮对话、批准/拒绝/取消报告、专家、扩展、自动化、模型检查和刷新后持久化）：

```bash
PYTHONPATH=. .venv/bin/python tests/browser_e2e.py
```

## 核验范围

| 能力 | 验收依据 |
| --- | --- |
| LangGraph 状态流转 | 覆盖离线问答、证据复核、审批中断、批准与拒绝、取消和引用编号校验 |
| SQLite 持久化 | 独立 Uvicorn 进程被强制终止后，用同一数据目录启动新进程并从 HTTP 恢复待审批任务 |
| 幂等写入 | 模拟应用状态未保存或成果写入后的退出；重试仍只有一份 Markdown，摘要与下载文件一致 |
| 本地知识 | 导入受支持文档、隔离工作空间、查找来源、回传引用、拒绝不支持文件 |
| 本机模型 | llama.cpp + 本地 Qwen 0.5B 实测模型发现、算术与带证据引用问答；Ollama 验证本机 HTTP 协议，未运行真实 Ollama 模型 |
| 扩展与安全 | 会话鉴权、同源保护、声明式扩展白名单、任务审计、审批记录、定时创建与停用 |
| 桌面启动器 | 在 Linux 对实际 Python 子进程核验独占端口、就绪检测、认证、会话及停止后端口回收；macOS 原生构建在 GitHub Actions 验证 |
| 调度 | 应用运行时实际创建到期流程，重复调度不重复创建，停用后不再触发 |

## 交付边界

该版本是单机本地运行版本。尚未交付多用户 RBAC / 企业 SSO、第三方 MCP / WASM 扩展运行、OCR、向量检索、外部云模型、macOS 签名公证或独立安装包。版本可显示任务计划、审计事件回放和结果，不宣称已实现逐 Token 直播或所有运行节点的在线取消。桌面源代码编译、真实设备安装、升级、性能基线分别验收，不以 Linux 后端的通过结果替代。

参考规划的模块实现按可运行证据验收。两份测试入口：[`test_engine.py`](../tests/test_engine.py) 与 [`test_api.py`](../tests/test_api.py)。
