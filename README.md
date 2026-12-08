# 小荷助手 · 网页版

在浏览器里对话、检索本地资料、从 PDF 回填 Excel，审阅后直接下载文件。后端由 Python、FastAPI、LangGraph 和 SQLite 驱动，无需安装桌面客户端。

[快速启动](#快速启动) · [使用指引](#使用指引) · [测试与能力边界](docs/acceptance.md) · [反馈问题](https://github.com/dadayuana/xiaohe-Agent/issues)

## 工作台

![小荷助手网页工作台，截图使用测试资料](docs/workbench.png)

| 场景 | 可以怎么用 |
| --- | --- |
| 资料问答 | 在工作空间导入资料，按内容检索，用带来源的证据回答 |
| 文件交付 | 报告批准后下载 Markdown；扫描 PDF 回填原 Excel 副本，可另下载核对记录 |
| 专家与技能 | 输入框点「+」引用专家或技能，直接随消息调用 |
| 自动化 | 创建本机周期任务，审阅到期生成的结果；服务停止时不运行 |

未配置模型时，可用本地证据模式查找并摘录资料。摘录不是模型生成的回答。

## 快速启动

准备 Git 和 Python 3.12；首次安装依赖需联网。

<details open>
<summary><strong>Linux / macOS</strong></summary>

```bash
git clone https://github.com/dadayuana/xiaohe-Agent.git
cd xiaohe-Agent
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m xiaohe
```

</details>

<details>
<summary><strong>Windows PowerShell</strong></summary>

```powershell
git clone https://github.com/dadayuana/xiaohe-Agent.git
cd xiaohe-Agent
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m xiaohe
```

</details>

把终端打印的完整启动链接复制到本机浏览器。链接包含一次性启动凭据，请勿转发。默认只监听本机 `127.0.0.1:8765`，按 **Ctrl+C** 停止。不支持直接公开部署，不要通过反向代理把服务暴露到公网。

数据默认保存在用户目录下的 `.xiaohe-agent`。可用 `XIAOHE_PORT` 修改端口、用 `XIAOHE_DATA_DIR` 移动数据目录。先停止服务，再备份整个目录，不要把用户数据或凭据提交到 Git。

## 使用指引

1. **建工作空间。** 为一项工作建立一个空间，避免检索时混入其他项目的资料。
2. **导入资料。** 在「知识中心」选择刚才的工作空间，把资料导入并确认可以检索。
3. **发起对话。** 点输入框「+」选附件、专家或技能，也可直接拖文件。Enter 发送，Shift+Enter 换行；模型回答时可以暂停或把后续消息加入队列。
4. **回填表格。** 上传一份原始 XLSX 和至少一份 PDF，点「+ → PDF 回填 Excel」，或提出回填请求。在结果中批准后下载表格副本及来源核对记录，不用从聊天框复制。
5. **查看记录。** 在「安全中心」查看审批与审计，在「自动化」管理周期任务。

### 扫描件需要本机 OCR

文字 PDF 不需要额外组件。扫描 PDF 需要系统能找到 `pdftoppm`（Poppler）和 `tesseract`，简体中文另装 `chi_sim` 语言包。例如 Ubuntu：`sudo apt install poppler-utils tesseract-ocr tesseract-ocr-chi-sim`。表格建议使用「字段名｜值」双列表单，或有明确编号／名称首列的表格。无法核对或原文冲突的字段留空，不改原文件。每份聊天附件最多 25 MB，每轮最多 8 份；可保存不支持解析的文件，但系统不会尝试执行它，也不会假装读出了内容。

### 可选：配置模型

- [Ollama](https://docs.ollama.com/quickstart)：安装并启动已下载的本机模型，默认地址 `http://127.0.0.1:11434`。到「模型中心」刷新后选择模型。
- [llama.cpp](https://github.com/ggml-org/llama.cpp)：启动本机 `llama-server`，再用环境变量 `XIAOHE_MODEL_PROVIDER=llamacpp` 和 `XIAOHE_MODEL_URL=http://127.0.0.1:8080` 启动小荷。默认不把任务交给外部模型。
- OpenAI 兼容网关：启动前设置 `XIAOHE_MODEL_PROVIDER=openai`、`XIAOHE_MODEL_URL`（HTTPS 根地址或以 `/v1` 结尾）和 `XIAOHE_MODEL_API_KEY`。在浏览器明确选择模型后才使用该网关。普通对话会发送本轮附件的提取文字和同模型的必要上下文；不会自动向网关发送整个知识库。不要将密钥写入仓库。表格 OCR 与回填只在本机执行，可设置 `XIAOHE_OFFICE_MODEL=1` 允许本机 Ollama 或 llama.cpp 辅助提出字段建议，最终仍以原文核对为准。
- `XIAOHE_OUTPUT_TOKENS` 用于设置请求的输出预算（默认 4096，上限仍受模型服务约束）。支持的 DeepSeek 兼容网关可尝试 `XIAOHE_LIGHT_REASONING=1`，这不会改变服务器的推理速度。

## 测试与反馈

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip check
.venv/bin/python -m pytest -q
```

Windows 以 `.\.venv\Scripts\python.exe` 替代上面的 Python 路径。浏览器复测命令和能力边界见[验收说明](docs/acceptance.md)。

反馈请附操作步骤、预期和实际结果，日志需脱敏。维护者：**[3049436875@qq.com](mailto:3049436875@qq.com)**。
