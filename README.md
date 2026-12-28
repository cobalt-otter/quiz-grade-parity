# Quiz Grade Parity

**Would the same selections earn the same credit after migration?** Compare a Canvas **Classic Quizzes** assessment with a question bank exported back out of Moodle. The offline CLI checks all possible answers and shows the smallest selections that expose grading changes. It does no conversion or import validation.

[中文快速开始](#中文快速开始) · [Scoring references and related tools](docs/research.md) · [MITNC-1.0](LICENSE)

## Quick start

Run from the repository root with Python 3.9+ and its standard library. No installation or network required. Run `python3 -m quiz_grade_parity --help` for a working example. Try the synthetic files first.

```sh
python3 -m quiz_grade_parity examples/canvas.xml examples/moodle-same.xml
python3 -m quiz_grade_parity examples/canvas.xml examples/moodle-changed.xml --markdown report.md
python3 -m quiz_grade_parity examples/canvas.xml examples/moodle-changed.xml
python3 -m quiz_grade_parity examples/canvas-unsupported.xml examples/moodle-changed.xml --json
```

| Exit | Meaning | Example result |
| --- | --- | --- |
| 0 | Every question matches within tolerance | 3 single choices and 8 multiple-answer subsets agree |
| 1 | A difference was found and every question was comparable | 3 of 8 multiple-answer subsets differ |
| 2 | Any invalid input, unmatched, ambiguous or unsupported question | Unknown Canvas rule on one question, differences retained on another |

In the second run Moodle gives **Five** a zero weight instead of −50%. Selecting **Four** and **Five** changes the grade from 0 to 0.5. Selecting all three changes 0.5 to full credit. Testing only the intended pair **Two** and **Four** misses both problems.

For your own check, confirm the original quiz came from **Canvas Classic Quizzes**. Unzip the original QTI export and locate the assessment XML containing `questestinterop/assessment/section/item`. After migration, export the corresponding questions from Moodle in **Moodle XML** format. Use the bank as re-exported, with one matching set of questions per run.

```sh
python3 -m quiz_grade_parity canvas.xml moodle.xml --json > report.json
```

Use a new report filename. Shell redirection truncates an existing file before the check starts. If either file cannot be read, the report lists errors and leaves `questions` empty.

Review file-level `errors` and question-level `issues` first. Then use `examples` to replay the selections manually in preview. Each example is the first for its change category, ordered by selection count then option text. A report includes question and answer text, so keep it as private as the source files.

## 中文快速开始

这个离线工具检查题目迁移后，同一组选项是否仍得到相同的分数和判定。它不转换文件，也不检查能否导入。请先确认来源是 **Canvas Classic Quizzes**，其他 QTI 系统即使生成相似的 XML，也可能采用不同的计分规则。

在仓库根目录运行以下命令。只需 Python 3.9 及以上版本，无须安装依赖或联网。

```sh
python3 -m quiz_grade_parity examples/canvas.xml examples/moodle-same.xml
python3 -m quiz_grade_parity examples/canvas.xml examples/moodle-changed.xml
python3 -m quiz_grade_parity examples/canvas-unsupported.xml examples/moodle-changed.xml --json
```

三次运行的预期退出码依次为 **0**（全部一致）、**1**（均可判定且存在差异）、**2**（存在无法判定的题目或文件错误，保留其他可判定结果）。第二个样例中，错误选项 Five 的扣分从 −50% 变成 0。勾选 Four 和 Five 会从 0 分变为半分，全选会从半分变成满分。只测试正确答案会漏掉问题。

实际使用时，解压 Canvas 原始 QTI 导出包，找到含有 `assessment/section/item` 的测验 XML。迁移完成后，将同一批题目从 Moodle 题库重新导出为 Moodle XML。将下方路径替换为这两个文件的位置。

```sh
python3 -m quiz_grade_parity canvas.xml moodle.xml --json > report.json
```

保存报告时请使用新文件名。命令行的 `>` 会在检查开始前清空已有文件。任一输入文件无法读取时，报告列出文件错误，`questions` 为空。

先检查文件级 `errors` 和题目级 `issues`，再根据 `examples` 中最少的选项组合到测验预览中复核。报告含题干和选项，请妥善保存。工具按唯一题干和选项文本配对，忽略顺序，按 Unicode NFC 规范化，区分大小写。多选最多 12 项。各选项的精确权重全部相同时，可直接确认所有组合得分一致。只要有一项权重不同，单选就逐项检查，多选则枚举所有子集。空集只作零分基线。

多选按 Canvas 的“选对数减选错数，最低为零，再除以正确选项总数”与 Moodle 的“各项分数求和，限制在 0 到 1”比较。归一化分数容差为百万分之一，判定等级变化始终报告。仅比较单题一次作答，不涉及总分权重或重试。输入须为 UTF-8，每个文件最多 8 MiB。未知规则、重复文本、富媒体和题型变化均无法判定。

## Comparison rules and limits

- **Coverage** counts every possible selection. When all corresponding weights are exactly equal, every selection has the same score on both sides. If any weight differs, even within tolerance, the checker evaluates every selection individually.
- **Matching** uses case-sensitive, unique stems and unique option text, independent of order. Text is normalized to Unicode NFC and whitespace runs collapse. HTML entities and simple attribute-free `div`, `p`, `br`, `span`, `b`, `i`, `em`, `strong`, `u` are supported in HTML text. Formatting distinctions disappear. Media, duplicate text, changed options and mode switches require review. Moodle category markers are skipped.
- **Canvas** requires one flat section with explicit `multiple_choice_question` or `multiple_answers_question` metadata. A single scoring condition must set SCORE to 100 on an exact key. For multiple answers the AND must cover every ID exactly once, with distractors negated. This identifies the answer key. Classic awards `max(0, correct selected − incorrect selected) / number of correct options`. A single choice earns 1 or 0. New Quizzes, generic QTI, question groups and custom formulas are outside scope. XML alone cannot verify origin.
- **Moodle** targets the core 4.5 multichoice model. Single choices retain their signed fraction. Multiple choices sum the percentages and clamp the normalized result to [0, 1]. The supported decimal percentages range from −100 to 100 with up to 12 decimal places. Each single option or every subset of up to 12 multiple options is checked. The empty subset is a zero baseline only, without predicting how unanswered attempts are recorded.
- **Differences** use exact rational arithmetic with an absolute tolerance of 0.000001 on normalized credit for rounding such as thirds. Scores below 0.000001 are wrong, above 0.999999 full, otherwise partial. A state change always counts. Full-credit changes and other score changes are disjoint. State changes can overlap both. JSON example scores are rendered as numbers.
- **Scope** covers one response per question. It excludes point weights, retries, feedback content, gradebook adjustments and aggregate grades. Only use trusted exports. Both XML files must be UTF-8, at most 8 MiB each, without DTDs or entity declarations.

## Verification

```sh
python3 -m unittest -v
```

Tested on macOS 27.2.1 arm64 with CPython 3.9.6 using synthetic XML. No live Canvas or Moodle instance was used. See [the model and its sources](docs/research.md).

本分支中本项目有权授权的原创材料使用 [MITNC-1.0](LICENSE)。已发布的旧版、第三方组件和单独标注许可的快照，均保留各自的原许可。


Version **1.1.0** adds a `summary` object to `--json` (`total`, `same`, `different`, `unsupported`, `total_combinations`, `total_differences`, `errors`), a `--version` flag, and an optional `--markdown NEW.md` file output (escaped Markdown table; written before stdout; existing files are never overwritten and write failure exits 2 with empty stdout). Exit codes `0`/`1`/`2` and existing JSON keys are unchanged. Single-choice scores are compared without clamping so a negative Moodle partial/penalty fraction remains distinguishable from a zero Canvas score.

## 1.2.0: question-level CSV and threshold gate

Add `--items-csv NEW.csv` (or both `--items-csv` and `--markdown NEW.md`) to write reports exclusively as new files using multi-target preflight and same-directory hard-link publication: existing files/symlinks are never overwritten and a failed export exits `2` with empty stdout leaving none of the requested files behind. CSV uses UTF-8 BOM, CRLF and `'` prefixes for formula-leading text. Add `--max-diff N` (non-negative integer) to exit `0` when `summary.total_differences <= N` and `1` above it; exit code `2` always wins. JSON `exit_code` matches the process exit code, and without the new flags output and exit codes are unchanged.


## 1.3.0: JUnit XML report and summary-only stdout

Add `--junit NEW.xml` to write a JUnit XML report exclusively to a new `.xml` file using the shared multi-target preflight/atomic publish/rollback pipeline (`same` rows pass, `different` emit `<failure>`, `unsupported` emit `<skipped>`; file-level input errors go to `<system-err>` with `errors="0"` while process exit stays `2`). `--max-diff` still gates the process exit code without altering real XML failure counts. Add `--summary-only` to print only the JSON `summary` object to stdout (files still keep full reports). Default outputs and exit codes without these flags are unchanged.
