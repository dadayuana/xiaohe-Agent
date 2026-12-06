<div align="center">
  <img src="docs/banner.svg" alt="小荷助手 · 企业级本地 Agent 工作平台" width="100%">
  <p><b>本地资料进，本地任务跑，审批后的成果可以带走。</b></p>
  <p><a href="#快速安装">快速安装</a> · <a href="#操作指引">操作指引</a> · <a href="docs/acceptance.md">测试与能力边界</a> · <a href="mailto:3049436875@qq.com">联系维护者</a></p>
</div>

## 工作台预览

![小荷助手工作台，使用验收示例数据](docs/workbench.png)

## 现在可以做什么

| 场景 | 实际流程 |
| --- | --- |
| 本地资料问答 | 新建工作空间 → 导入文档 → 检索原文 → 查看带来源的摘录，或选择本机模型生成回答 |
| 报告交付 | 创建报告任务 → 查看计划与生成内容 → 人工批准或拒绝 → 下载 Markdown；重启后仍可处理待审批任务 |
| 周期工作流 | 设置本地定时流程 → 到期生成证据复核任务 → 在安全中心批准成果写入；关闭应用后停止运行 |
| 专家与能力管理 | 配置专家指引、查看技能和连接器、登记受限声明式扩展；第三方代码不会被执行 |

默认不联网推理。没有模型时，**本地证据模式**会查询和摘录资料，不把摘录说成大模型答案。应用使用 Python、LangGraph、FastAPI、SQLite，桌面外壳使用 Tauri 2 / Rust。

## 快速安装

### macOS / Linux：本地网页工作台

需要 Git 与 **Python 3.12**，首次安装依赖需要联网。

```bash
git clone https://github.com/dadayuana/xiaohe-Agent.git
cd xiaohe-Agent
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m xiaohe
```

在本机打开终端打印的完整启动链接。链接含会话凭据，请勿转发。关闭前可以用 Ctrl+C 停止服务。默认监听 `127.0.0.1:8765`，数据保存在 `~/.xiaohe-agent`；可通过 `XIAOHE_PORT`、`XIAOHE_DATA_DIR` 修改。不要将本地服务经反向代理暴露到互联网。

### macOS：Tauri 桌面源代码运行

安装 [Tauri macOS 前置依赖](https://v2.tauri.app/start/prerequisites/) 和 Python 3.12。完成上面的 Python 依赖安装后，停止手动启动的网页工作台，再按[桌面端手册](desktop/README.md)启动。桌面端由本机 Rust 外壳管理本地 Python 进程；这里提供源代码启动方式，不是已签名或公证的 DMG。

### 可选：使用本机 Ollama / llama.cpp

- Ollama：按 [官方快速入门](https://docs.ollama.com/quickstart)安装，下载适合硬件的本地模型并启动服务器。默认连接 `http://127.0.0.1:11434`；在「模型中心」刷新后选择已安装的模型。
- llama.cpp：启动本机 `llama-server` 后，以 `XIAOHE_MODEL_PROVIDER=llamacpp XIAOHE_MODEL_URL=http://127.0.0.1:8080 .venv/bin/python -m xiaohe` 启动。仅支持主动配置的本机监听地址，不回退到外部云模型。

## 操作指引

1. 打开「工作空间」，创建一个项目。后续导入和任务都选同一个工作空间。
2. 打开「知识中心」，导入带文字层的 PDF 或 UTF-8 的 TXT、Markdown、CSV、JSON。输入原文里的关键词，先验证能搜到，再发起任务。
3. 在「工作台」或「AI 对话」选择模型、专家和任务类型。先试「根据费用说明，列出差旅报销上限」；离线模式会展示命中的原文和来源。
4. 选「报告」或「工作流」运行。生成预览后在任务详情批准，再下载 Markdown。拒绝或取消不会生成文件。
5. 在「安全中心」检查审批及审计记录；在「自动化中心」创建或停用周期任务。调度仅在运行时在线时执行。
6. 关闭应用后备份整个数据目录，包含业务库、LangGraph 检查点和成果。不要同步正在写入的 SQLite 文件，也不要把数据目录提交到 Git。

## 测试与贡献

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

看[验收记录](docs/acceptance.md)区分已实测、依赖本机环境与尚未交付的部分。反馈问题请写清平台、操作步骤、预期和实测结果，日志请先脱敏。联系邮箱：**3049436875@qq.com**。

原仓库说明：小荷助手是企业级 Agent 系统。
