# Academic PDF Translation

面向英文科研论文、学位论文章节和工程技术报告的完整简体中文翻译 Skill。它强调全文覆盖、术语一致、技术含义准确，以及公式、图表、引用和参考文献的完整保留。

> 适合需要“完整翻译并形成可交付成果”的学术 PDF；不用于短句、日常文本或只需摘要的翻译任务。

## 主要能力

- 按原文顺序完整翻译，不以摘要或节选替代全文。
- 使用正式、自然的中国大陆学术中文。
- 在全文范围内统一专业术语和缩写。
- 保留数值、单位、变量、希腊字母、上下标、公式及其编号。
- 保留图、表、脚注、交叉引用、引文标记和参考文献编号。
- 翻译可可靠辨认的图题、表题、坐标轴、图例、标注和表格文本。
- 对扫描件和复杂双栏版式进行阅读顺序与 OCR 风险检查。
- 生成 PDF 时进行逐页渲染、内容覆盖和排版质量检查。
- 对无法可靠识别的内容明确标注，不凭空猜测。
- 仅在论文领域匹配时按需读取专业 reference，避免把某一学科的术语映射套用于其他领域。

## 默认行为

| 项目 | 默认设置 |
| --- | --- |
| 源语言 | 英语 |
| 目标语言 | 简体中文 |
| 文体 | 正式学术中文 |
| 翻译范围 | 完整翻译 |
| 输出模式 | 正文为完整简体中文译文 |
| 交付格式 | 中文译文 PDF |
| 论文题名 | 英文原题逐字保留，置于中文译题正上方。PDF 中两者均放在首页 |
| 结构 | 保留标题、摘要、关键词、章节、图表、公式、引用、致谢和声明 |
| 专有名称 | 人名、机构、期刊、产品、软件、标准和仪器型号通常保留原文 |
| 参考文献 | 保留完整列表及原始语言，除非用户明确要求翻译 |

默认生成并验证中文译文 PDF。用户明确指定其他格式时，按指定格式交付。双语对照、学习笔记、术语表、参数表和文献综述笔记均需单独提出。

## 内容校对与 PDF 排版

翻译前记录原文页码和条目编号，翻译后检查是否漏译、错位或丢失引文。遇到数值与方向或试样绑定的结论，按原文位置逐条核对。操作方法见[内容审查流程](references/content-audit.md)。

技能包含可复用的 PDF 排版和检查脚本。用当前模型完成翻译后，按顺序记录正文、图注和表格，生成 PDF 并逐页检查。运行环境、输入示例和复测命令见 [PDF 工作流程](references/pdf-workflow.md)。[两页英文测试论文](examples/short-paper/source.pdf) 使用自制示意图和演示数据。

## 领域参考文件

`SKILL.md` 保持跨学科通用；专业术语规则通过 `references/` 按需加载。第一版包含：

- [`materials-manufacturing.md`](references/materials-manufacturing.md)：适用于材料科学、机械与制造工程、机械加工、表面工程、焊接与连接、增材制造。

只有当论文实质上属于上述领域时才读取该文件。其他学科直接根据论文全文和对应领域的学术惯例建立内部术语表，不会自动套用材料制造术语。

## 安装

### 使用 Skill Installer

在 Codex 中调用 `$skill-installer`，并要求它从本 GitHub 仓库安装 `academic-pdf-translation`。例如：

```text
$skill-installer 请从 https://github.com/sanqiao624/academic-pdf-translation-skill 安装 academic-pdf-translation
```

安装后如果没有立即出现在 Skill 列表中，请重启 Codex。

### 手动安装到用户目录

将仓库完整复制到用户级 Skill 目录，包括 scripts、references、examples、tests 和 requirements.txt，并使用目录名 academic-pdf-translation：

```text
~/.agents/skills/academic-pdf-translation/
├── SKILL.md
└── references/
    └── materials-manufacturing.md
```

部分现有 Codex 配置使用以下兼容位置：

```text
~/.codex/skills/academic-pdf-translation/
├── SKILL.md
└── references/
    └── materials-manufacturing.md
```

### 安装到单个仓库

如果只希望某个项目使用该 Skill，请放入仓库的 `.agents/skills`：

```text
<repository>/.agents/skills/academic-pdf-translation/
├── SKILL.md
└── references/
    └── materials-manufacturing.md
```

## 使用方法

在提示词中显式调用 Skill，并附上或指定需要翻译的 PDF：

```text
$academic-pdf-translation
请完整翻译这篇英文论文。保留原图、公式、图表编号和参考文献。
```

双语对照示例：

```text
$academic-pdf-translation
请按“英文原段落在前、中文译文在后”的形式完整翻译，保留全部公式、图表和引用编号。
```

带学习资料的示例：

```text
$academic-pdf-translation
请先完成中文全文翻译，再另附术语表和实验参数表。
```

当前论文的明确要求始终优先于 Skill 默认设置。

## 工作原则

1. 先检查全文结构、研究主题、方法、变量、图表、公式和参考文献组织。
2. 识别论文所属领域，按需读取匹配的专业 reference，再建立内部全局术语表。
3. 按语义完整的章节或段落组连续翻译。
4. 检查句子覆盖、术语一致性以及数字、单位、符号和引用对应关系。
5. 对全文进行全局审校；如交付 PDF，再进行逐页渲染和视觉检查。

翻译由当前模型完成。OCR、文本提取、版式检查和 PDF 生成工具只能作为辅助，不应用机器翻译服务替代正式翻译，除非用户明确要求。

## 完成标准

只有满足以下条件，任务才应被视为完成：

- 所有要求翻译的正文都有对应译文；
- 技术术语和缩写在全文中保持一致；
- 公式、符号、数字、单位和参考文献保持完整；
- 图表、题注及交叉引用得到保留和正确对应；
- 模糊或无法辨认的内容已明确标记，而非猜测；
- 用户要求的输出文件已经通过内容检查和视觉检查。

## 使用限制

- 复杂公式、双栏排版和低质量扫描件可能需要额外的人工核对。
- 中文重排后的 PDF 页数可能与原文不同，优先保证内容完整和对应关系，而不是强行保持原页码。
- PDF 交付依赖运行环境具备可靠的文本提取、渲染、PDF 生成工具和可嵌入的中文字体。
- Skill 不会绕过论文的访问控制、版权限制或付费墙；使用者应确保拥有处理和翻译源文件的合法权限。
- Skill 不能代替相关领域专家对拟正式发表译文所做的最终审校。

## 目录结构

```text
academic-pdf-translation-skill/
├── SKILL.md
├── README.md
├── requirements.txt
├── scripts/                 # 排版与校验
├── references/              # 领域术语与 PDF 工作流程
├── examples/short-paper/    # 英文原件、示意图与固定译文
├── tests/                   # 正例与故障检测用例
└── LICENSE
```

## 贡献

欢迎通过 Issue 或 Pull Request 提交改进建议。建议优先报告可复现的问题，例如术语路由不准确、双栏阅读顺序错误、公式或引用丢失，以及 PDF 排版验证遗漏。

修改 `SKILL.md` 时，请保持以下原则：完整翻译、不擅自总结、术语全局一致、技术信息不失真，并避免加入只适用于单篇论文的规则。

## 许可证

本项目采用 [MIT License](LICENSE)。
