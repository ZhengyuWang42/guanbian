**Language**: **English** | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md)

# Guanbian · AI Evolution Atlas

*Trace what changed. Understand why.*

**[Explore the live atlas](https://guanbian.uk/)**

---

> 居则观其象而玩其辞，动则观其变而玩其占。
>
> *In stillness, one contemplates the images and ponders the words. In action, one observes the changes and reflects upon the divinations.*
>
> — *I Ching (Book of Changes), The Great Commentary, Part I*

## About Guanbian

Guanbian (观变) connects the history of AI research with the models and products people use. Start with a question and follow the evidence across the atlas.

- **What changed with the Transformer?** Find it on the [historical timeline](https://guanbian.uk/#/history), then explore [technical paradigms](https://guanbian.uk/#/paradigms) to see how attention changed the way models process sequences.
- **When could people actually use a model?** Compare the release history of GPT models in [Models](https://guanbian.uk/#/models) with feature updates in [Products](https://guanbian.uk/#/products). Check [Sources](https://guanbian.uk/#/sources) for the dates and access conditions in the original announcements.

## What the atlas covers

| Area | Questions and materials |
| --- | --- |
| History | Which milestones changed the direction of AI research? |
| Foundations | How do mathematics, statistics and computer science inform a method? |
| Core techniques | Machine learning, deep learning, Transformers, generative models and multimodal systems |
| AI engineering | Training, inference, retrieval-augmented generation, agents and engineering trade-offs |
| Models | Model families, releases and technical approaches across labs |
| Products | Features, use cases, access conditions and changes over time |
| Sources | Papers, official documentation, technical reports, model cards and source code |

Coverage includes OpenAI, Anthropic, Google, DeepSeek, Alibaba (Qwen), Zhipu (GLM) and Moonshot AI (Kimi), alongside other research groups, open-source communities and product teams.

## From information to knowledge

**Discover → Archive → Verify → Explain → Connect → Revise**

A report can point to a new development. To establish what changed, we look for the original paper, release notes or code, check the relevant version and record what the evidence supports. Multiple stories based on the same announcement share a single source.

The atlas distinguishes verified facts, reported claims, open questions and editorial interpretations. Coverage volume says little about technical progress, and a single benchmark cannot capture everything a model or research group can do. When evidence changes, we retain the earlier record and explain the revision.

## How the atlas works

The **local research system** archives source versions, links evidence to claims and preserves revisions. It tracks three distinct times.

| Time | Question |
| --- | --- |
| Valid time | When did the change take effect? |
| Knowledge time | When could the public first have known about it? |
| Recorded time | When did the system record it? |

A report published in June might describe an experiment from March. The distinction matters when asking what a reader could have known in April.

The **public website** serves reviewed snapshots as static files. Readers can explore timelines, articles and sources without connecting to the research database.

## Where Guanbian is headed

We aim to document more model and product histories worldwide, explain the engineering choices behind them and make it easier to move between a technical claim and its original evidence.

## Inside this repository

```text
guanbian/
├── src/                # Research engine and data processing
├── frontend/src/       # Interactive atlas and reading interface
├── frontend/scripts/   # Demo data, build script and browser tests
├── seeds/              # TypeScript declarations for data structures only
└── tests/              # Offline Python tests and fixtures
```

The site’s articles, complete research database, third-party archives, private reviews and deployment configuration are excluded. [Visit the live atlas](https://guanbian.uk/) to read the full collection.

## Technology stack

| Layer | Tools |
| --- | --- |
| Research and storage | Python 3.12, SQLAlchemy, SQLite |
| Local API | FastAPI |
| Frontend | React, TypeScript, Vite |
| Charts and math | Apache ECharts, KaTeX |
| Development and testing | uv, npm, pytest, Playwright, Ruff, mypy |
| Live site | Cloudflare Workers |

<details>
<summary><strong>Local demo for developers</strong></summary>

This fictional dataset runs locally only. It is separate from the research published on Guanbian.

### Run the fictional demo

Use Python 3.12 and Node.js (22.12 or later recommended) with npm. The demo runs locally without a research database.

```bash
git clone https://github.com/ZhengyuWang42/guanbian.git
cd guanbian
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend run build:demo
python -m http.server 8080 --bind 127.0.0.1 --directory frontend/demo-dist
```

Open the [timeline](http://127.0.0.1:8080/#/history). A fictional team studies harbor sounds, publishes a model experiment and opens a product trial. Hold Ctrl and scroll to zoom. Select **完整视窗** to reset. In [source search](http://127.0.0.1:8080/#/sources), enter **发布实验记录** and follow the result back to the timeline.

The demo interface is in Simplified Chinese. It covers history and source search. Edit [demo-events.json](frontend/scripts/demo-events.json) and rebuild to try your own events.

### Tests

After building the demo, run these commands from the repository root in a second terminal. Python tests require uv.

```bash
npm --prefix frontend exec -- playwright install chromium
npm --prefix frontend run test:demo
uv sync --locked
uv run --locked pytest -q
```

Playwright checks zoom, search, navigation, mobile layout and rejection of corrupted data. The Python tests exercise archiving, locking, backup and recovery.

</details>

## Sources and licensing

The original software, accompanying technical documentation and fictional demo data use the [MIT License](LICENSE). Keep the copyright and license notices with copies or substantial portions of the software. This grant excludes the website’s research content and brand assets. Third-party materials remain subject to their respective terms.

## Feedback

[Open an issue](https://github.com/ZhengyuWang42/guanbian/issues) to suggest a correction, source or research topic. For corrections, please include the entry, the relevant date or version and a link to the original evidence.

---

**[Guanbian · 观变](https://guanbian.uk/)** · Explore how AI changes and why.
