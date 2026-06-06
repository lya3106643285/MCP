# Paper Audit Agent（论文真实性/正确性审查）

本项目基于 `tools.py/tools2.py` 里的文献检索函数（Crossref / arXiv / DOAJ / 百度学术），对用户给出的论文/参考文献做：

- **真实性审查**：是否能在多个数据库中检索命中
- **正确性审查**：标题/作者/年份/DOI 等元数据是否与权威源一致
- **可选 Qwen 报告**：接入阿里云 Qwen（DashScope OpenAI 兼容模式）生成审查报告（严格基于证据 JSON，禁止编造）

## 1. 安装

```bash
pip install -r requirements.txt
```

## 2. 配置（Qwen Key）

当前项目已改为通过 `openai` SDK 兼容接口调用 Qwen，密钥配置方式为：

- 在 `qwen_client.py` 顶部替换为你自己 key：
  ```python
  _QWEN_API_KEY = "YOUR_QWEN_API_KEY_HERE"
  ```

## 3. 运行（CLI）

#### 运行方式一：paper_agent_llm.py **(智能体模式)**

想让模型自己“思考”并自主调用工具，最终输出自然语言 由大模型根据工具调用结果生成的自然语言报告。：

```bash
python paper_agent_llm.py "请审查这条参考文献：Wang, J., et al. (2023). Deep Learning in Image Recognition. Journal of Computer Science."
```

#### 运行方式二： paper_audit_agent.py **(结构化模式)**

想要一个严谨的打分报告和多数据库对比  由人工设计流程，最终输出结构化json， 可通过--no-qwen选择是否接入Qwen生成报告：

```bash
python paper_audit_agent.py "Vaswani, Ashish. Attention Is All You Need. 2017. doi:10.48550/arXiv.1706.03762"
python paper_audit_agent.py "Attention Is All You Need (2017) Vaswani doi:10.48550/arXiv.1706.03762" --no-qwen
```

带用户主张（会写入报告，但“事实核验”仍只基于检索证据）：

```bash
python paper_audit_agent.py "Attention Is All You Need. 2017." --claims "该论文发表于 Nature 2017 年"
```

## 4. 启动 MCP Server

```bash
python mcp_paper_audit_server.py
```

暴露工具：

- `audit_paper(reference: str, claims?: str, use_qwen?: bool) -> dict`
- `audit_paper_json(reference_json: str, use_qwen?: bool) -> dict`
