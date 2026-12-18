**Language**: [English](README.md) | **简体中文** | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md)

# 观变 · 人工智能演化图谱

**AI EVOLUTION ATLAS**

*不止记录变化，更理解变化。*

**[访问观变官网](https://guanbian.uk/)**

---

> 居则观其象而玩其辞，动则观其变而玩其占。
>
> ——《周易·系辞上》

## 关于观变

观变（Guanbian）是一个持续更新的人工智能知识与研究平台。你可以从一个具体问题出发，沿着时间线，追溯一项技术从研究构想到产品应用的过程。

- **Transformer 改变了什么？** 在[历史里程碑](https://guanbian.uk/#/history)中找到 Transformer，再到[技术范式](https://guanbian.uk/#/paradigms)了解注意力机制怎样改变了模型处理序列的方式。
- **模型发布后，用户什么时候才能用上？** 对照[模型演化](https://guanbian.uk/#/models)中的 GPT 系列与[产品演化](https://guanbian.uk/#/products)中的 ChatGPT 功能更新，再到[信息源检索](https://guanbian.uk/#/sources)查阅原始公告，核对开放日期和适用范围。

## 核心内容

| 研究领域 | 关注的问题与资料 |
| --- | --- |
| 历史演化 | 哪些里程碑改变了人工智能的研究方向？ |
| 科学基础 | 数学、统计学与计算机科学如何支撑一种方法？ |
| 核心技术 | 机器学习、深度学习、Transformer、生成式模型与多模态技术 |
| AI 工程 | 模型训练、推理、检索增强生成、智能体与工程取舍 |
| 模型演化 | 不同机构的模型家族、版本与技术路线 |
| 产品演化 | 功能、应用场景、开放范围及其变化 |
| 研究来源 | 原始论文、官方文档、技术报告、模型卡与源代码 |

研究范围涵盖 OpenAI、Anthropic、Google、DeepSeek、阿里巴巴（通义千问）、智谱（GLM）、月之暗面（Kimi），也持续扩展至全球其他研究机构、开源社区和产品团队。

## 从信息到知识

**发现线索 → 归档资料 → 核验证据 → 研究解读 → 关联图谱 → 持续修订**

一条报道可以引出一个研究问题。要弄清实际发生了什么，还得找到原始论文、发布公告或代码，核对日期、版本和适用范围。多篇报道如果都转述同一份公告，追溯到的仍是同一份证据。

观变区分已核实的事实、公开报道、待核实信息和研究性解释。报道多少不能衡量技术进步，单项指标也难以概括一个模型或一家机构的综合实力。资料有缺口时，保留疑问。新证据出现后，补充解释并留下修订记录。

## 系统架构

**本地研究系统**负责资料采集、版本归档、证据核验、历史记录与知识编辑。研究一件事时，需要分清三个时间。

| 时间维度 | 回答的问题 |
| --- | --- |
| 有效时间（Valid Time） | 变化在什么时候实际发生或生效？ |
| 公开知识时间（Knowledge Time） | 公众最早什么时候能够知道这件事？ |
| 系统记录时间（Recorded Time） | 系统什么时候收录了这条记录？ |

假如六月发布的报告披露了三月的实验，回看四月时，就要区分“当时已经发生”和“当时已经公开”。

**公开阅读系统**将经过审阅的知识快照生成为静态网站。读者可以浏览交互式时间轴、阅读技术文章、追溯原始资料。网站不直接连接研究数据库。

## 项目方向

观变将继续扩展全球模型与产品的演化记录，深入解释技术原理与工程取舍，让读者更容易从一项技术主张找到支持它的原始证据。

## 仓库结构

```text
guanbian/
├── src/                # 研究引擎与数据处理
├── frontend/src/       # 交互式图谱与阅读界面
├── frontend/scripts/   # 示例数据、构建脚本与浏览器测试
├── seeds/              # 仅包含数据结构的 TypeScript 类型声明
└── tests/              # 离线 Python 测试与测试样本
```

本仓库不包含正式网站的知识正文、完整研究数据库、第三方原文归档、内部审核记录和部署配置。完整内容请访问[观变官网](https://guanbian.uk/)。

## 技术栈

| 层级 | 技术 |
| --- | --- |
| 研究与存储 | Python 3.12, SQLAlchemy, SQLite |
| 本地接口 | FastAPI |
| 前端 | React, TypeScript, Vite |
| 图表与公式 | Apache ECharts, KaTeX |
| 开发与测试 | uv, npm, pytest, Playwright, Ruff, mypy |
| 官网部署 | Cloudflare Workers |

<details>
<summary><strong>开发者本地示例</strong></summary>

以下虚构数据仅用于本地开发和测试，官网不收录这组示例。

### 在本地运行示例

准备 Python 3.12、Node.js（建议 22.12 或更高版本） 和 npm 即可。示例无需研究数据库。

```bash
git clone https://github.com/ZhengyuWang42/guanbian.git
cd guanbian
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend run build:demo
python -m http.server 8080 --bind 127.0.0.1 --directory frontend/demo-dist
```

打开[潮声实验时间轴](http://127.0.0.1:8080/#/history)，跟随虚构的萤港小组，从提出研究问题、公布模型实验记录，一路看到产品开放试用。按住 Ctrl 滚动鼠标缩放时间轴，点击“完整视窗”复位。在[信息源检索](http://127.0.0.1:8080/#/sources)中搜索“发布实验记录”，从资料详情回到相应节点。

示例使用简体中文，演示历史时间轴和资料检索。你可以编辑 [demo-events.json](frontend/scripts/demo-events.json)，重新构建后观察变化。

### 运行测试

完成示例构建后，在仓库根目录另开终端运行以下命令。Python 测试需要 uv。

```bash
npm --prefix frontend exec -- playwright install chromium
npm --prefix frontend run test:demo
uv sync --locked
uv run --locked pytest -q
```

Playwright 检查图表缩放与复位、资料筛选、节点跳转、手机布局和损坏文件拦截。Python 测试覆盖归档、并发锁、备份与恢复。

</details>

## 来源与许可

本仓库原创软件、配套技术文档和虚构示例数据采用 [MIT 许可证](LICENSE)。分发软件副本或其实质性部分时，请保留版权和许可声明。官网知识内容与品牌素材不在上述授权范围内。第三方材料遵循各自的许可条款。

## 反馈与交流

欢迎通过 [GitHub Issues](https://github.com/ZhengyuWang42/guanbian/issues) 更正事实、补充来源或建议研究方向。提交纠错时，请附上具体条目、相关日期或版本，以及原始资料链接。

---

**[观变 Guanbian](https://guanbian.uk/)** · 观察人工智能的变化，理解变化背后的规律。
