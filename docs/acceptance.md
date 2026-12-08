# 网页版验收与使用边界

## 复测

在 Python 3.12 的干净环境中安装运行和测试依赖：

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pip check
.venv/bin/python -m pytest -q
```

Linux / macOS 上的浏览器复测（安装 Chromium，或用 `CHROMIUM_BIN` 指向已有可执行文件）：

```bash
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python scripts/browser_smoke.py
PYTHONPATH=. .venv/bin/python tests/browser_e2e.py
PYTHONPATH=. .venv/bin/python tests/browser_chat_new.py
```

## 核验重点

| 能力 | 检查内容 |
| --- | --- |
| 浏览器工作台 | 验证本机启动、一次性会话引导、页面导航、桌面与窄屏布局。 |
| 证据与上下文 | 检查匹配资料的引用，工作空间隔离，缺少依据时是否清楚说明。 |
| 任务交付 | 核对预览、审批、拒绝和下载；重新启动后检查待审批任务。 |
| 附件和表格 | 核对工作空间隔离；用两张无文字层 PDF 回填 XLSX，下载后检查数值、公式、样式、空项和来源。 |
| 流式回复 | 模拟本机网关验证分段出字、异常断流自动续接、仍不完整时保留内容、暂停后携带前文。 |
| 模型 | 单独检查真实模型可发现性、服务响应、超时及网关不可用时的提示。 |
| 审计与调度 | 查验审批记录；确认到期流程只创建一次，停用后不会触发。 |

## 使用边界

扫描件需要本机 Poppler、Tesseract 和对应语言包；没有这些工具时，OCR 测试会明确跳过。未经验证的任意 Excel 版式、合并版式和高级 Excel 特性不承诺自动回填或完全保留。

项目以本机浏览器运行，不包含桌面外壳、安装包、系统级电脑操控或托盘。当前不是公开部署的多租户服务，不包含企业 SSO 或开放执行第三方 MCP/WASM 插件。模型连通性和推理耗时需要在目标机器与服务中实测，不能用模拟服务的测试替代。

参见 [后端流程测试](../tests/test_engine.py)、[API 测试](../tests/test_api.py)与[浏览器验收脚本](../tests/browser_e2e.py)。
