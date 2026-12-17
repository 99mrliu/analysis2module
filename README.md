# Analysis2Module

把科研 Notebook、Python 仓库或论文配套代码里已经跑通的分析步骤，转换成可独立调用、可复核的 Python 计算模块。

*Turn existing research code into reusable Python operators with typed interfaces, source provenance, and validation evidence.*

## 一、好任务

### 1.1 解决什么问题？

一段分析在原作者的 Notebook 里跑通后，接手的人往往还要确认执行哪些单元格、路径在哪里改、变量从哪一步来、用了哪些依赖，以及重写后结果有没有变。AI 可以帮忙写代码，但确认这些条件和复核结果仍然要花时间。

Analysis2Module 把**计算入口、输入输出、源码出处、依赖和验证证据**一起保存下来。例如，一支团队处理完第一个队列后，可以把特征处理步骤和对应样例留给后续项目。接手人先用原样例复跑、确认新数据符合输入约定，再将这一步用于第二个队列。代码或依赖升级时，原样例也能用来检查计算行为是否改变。积累下来的资产可以用于交接、复现和组装既有计算步骤。

### 1.2 具体任务是什么？

用仓库内置的虚构分析示例生成三个算子，静态检查生成结果，再以 `["a", "b"]` 为输入复测 `normalize`。原始 Notebook、生成算子和独立预期值应一致，输出为 `["a", "b", "a", "b"]`。

- 输入材料：[示例 Notebook](assets/analysis.example.ipynb)、[配套 Python 代码](assets/analysis_helpers.example.py)和[示例 Blueprint](assets/module-blueprint.example.json)。
- 可直接交给 Agent 的 Prompt：

> 使用 Analysis2Module 处理仓库内置示例。先校验 Blueprint 并生成评审说明，等我确认后再生成 Python 算子、端口级 DAG 和依赖说明。先做静态检查。获得执行确认后，用 Blueprint 内置输入对照原始实现、生成的 normalize 算子和预期输出，保留验证报告。

## 二、好作品

### 2.1 实际做出了什么？

仓库提供 [SKILL.md](SKILL.md)、四个 Python 脚本、[Blueprint 规范](references/blueprint-schema.md)和可运行的示例。支持本地 Skill 的 Agent 可以从 [SKILL.md](SKILL.md) 开始。也可直接从命令行复测，无需配置模型或 API Key。以下命令使用 Python 3.11 或更新版本，内置示例只用 Python 标准库。

```bash
git clone https://github.com/99mrliu/analysis2module.git
cd analysis2module
```

在仓库根目录运行，先检查 Blueprint 并打开生成的评审说明。

```bash
a2m_out="$(mktemp -d)"

python3 scripts/check_blueprint.py assets/module-blueprint.example.json

python3 scripts/render_scaffold.py assets/module-blueprint.example.json \
  --output "$a2m_out" --review-only

cat "$a2m_out/review.md"
```

审核通过后生成模块并做静态检查。下面的命令沿用同一个终端会话里的 `a2m_out`。

```bash
python3 scripts/render_scaffold.py assets/module-blueprint.example.json \
  --output "$a2m_out"

python3 scripts/validate_assets.py assets/module-blueprint.example.json \
  --scaffold "$a2m_out/scaffold" \
  --report "$a2m_out/validation-static.json"
```

确认可以执行这个内置示例后，再对照运行结果。自定义案例需要先审核来源代码，在合适的环境中执行。验证脚本使用临时目录和超时，执行隔离依赖外部环境。

```bash
python3 scripts/validate_assets.py assets/module-blueprint.example.json \
  --scaffold "$a2m_out/scaffold" \
  --report "$a2m_out/validation-executed.json" --execute
```

| 文件 | 内容 |
| --- | --- |
| `module-blueprint.json` | 可编辑的计算契约，记录来源、端口、实现策略和样例 |
| `review.md`、`checks.json` | 人工评审说明和结构校验结果 |
| `scaffold/operators/*.py` | 源码抽提或公开 API 封装生成的 Python 算子，按需提供 CLI |
| `scaffold/workflow/dag.json` | 算子依赖和端口连接 |
| `scaffold/environment.json` | 已声明的环境和依赖信息 |
| `validation-static.json`、`validation-executed.json` | 以上命令生成的静态检查与执行对照报告 |

### 2.2 有什么好方法？

**先确定计算边界。** Agent 从目标输出回溯到相关源码，把输入输出、序列化格式、依赖、来源位置和待确认项写入 Blueprint。人先审核这些判断，脚本再检查端口、类型、依赖和环路。换人接手时，Blueprint 仍可作为后续修改和复测的依据。

**尽量保留原实现。** 有合适的公开 API 时优先封装调用。对可静态分析的 Python 源码，按语法树抽提需要的代码，把硬编码路径转为参数，把下游需要的变量转为显式输出。依赖闭包、交互状态或对象边界无法确定时，使用 `manual_review` 记录需要人工确认的地方。详见[转换规则](references/routing-rules.md)。

## 三、好效果

### 3.1 效果怎么样？

本仓库的内置示例可生成 `load_data.py`、`normalize.py`、`compare.py`，三个算子通过静态检查。执行对照覆盖 `normalize_minimal`，原实现和生成算子都得到 `["a", "b", "a", "b"]`，与独立预期值一致。报告状态为 `output_matched`。

开发版的独立案例记录还包括 Biopython 公开 API 的 GC 含量 0.5、emcee Notebook 的拟合结果一致，以及 Dijkstra 仓库的三组最短路径结果一致。这些案例的原始验证报告随开发版保存。本仓库可直接复测上述内置示例。

### 3.2 亮点是什么？

复核可以做到算子粒度。接手人能从接口追到原始源码，看到某一步只是通过静态检查，还是已经用明确的输入与预期结果做过执行对照。依赖升级或更换输入时，也有依据选择哪些用例需要重跑。

### 3.3 遗憾是什么？

- **目前只做到资产生产。** 算子可以经 CLI 手动调用，下游 Agent 和工作流还缺少统一的发现、选版和调用入口。新任务的运行与验证结果也尚未按模块版本回写，资产生产、消费与维护还没有形成闭环。
- **复杂分析仍需要人工适配。** 隐式 Notebook 状态、复杂对象、连续 API 调用，以及只有论文描述而缺少配套源码的情况，都可能停在 Blueprint 和人工复核阶段。
- **迁移和科学验证还有工作量。** 依赖报告是复跑线索，完整环境仍需按项目准备。静态检查、运行成功、样例输出一致和科学结论有效，各自需要相应的证据。
- **跨项目复用仍待评估。** 当前结果主要来自本地样例和开发案例。基础 Agent 的同条件对照、换人换数据的复用测试，以及玻尔科学空间的端到端安装测试仍待完成。端口级 DAG 接入 WDL 或 Nextflow 也需要额外适配。

## 开发记录

开发中有一次验证使用了相同的参数绑定逻辑。原实现和模块都算出了 151，独立预期值却是 106。这个案例促使我们把独立预期值加到验证条件里。遇到带位置专用参数、需要跳过中间默认值的函数，仍建议复核生成后的参数绑定。

## 许可证

自有代码与内置示例使用 [MIT 许可证](LICENSE)。开发验证案例的第三方来源、版本和许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [licenses/](licenses/)。
