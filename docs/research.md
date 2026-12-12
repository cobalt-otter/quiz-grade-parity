# Checking a migrated question bank · 迁移后如何核分

Suppose a question has two correct choices, A and B, and a distractor, C.
Selecting A and B earns full marks on both systems. Selecting A and C earns
zero in Canvas Classic. In a Moodle export with weights +50%, +50%, 0%, that
same selection earns 50%. Selecting all three even earns full marks in Moodle.
An instructor who previews only the intended answer could miss both changes.

如果 A、B 正确，C 是干扰项，单看标准答案，迁移前后都是满分。但若 C 的扣分被改成零，
选 A 和 C 就可能从零分变成半分，全选还可能变成满分。核对时保留原导出文件，
在 Moodle 导入后重新导出同一批题。按报告中的选项在两边预览，核实差异，调整后再导出重跑。
只比较转换前后的文件，无法观察导入时对分值的调整。

## Related workflows

Reviewed on 2026-12-12 using GitHub repository and code search, project READMEs
and the official guides below. Searches included `canvas qti moodle`,
`"Moodle XML" "partial credit"`, `qti scoring simulator` and
`canvas moodle grading parity`. The findings below cover the documented
workflows of the projects reviewed.

| Project | What a teacher can do | What remains to check |
| --- | --- | --- |
| [Canvas QTI to Moodle XML](https://github.com/jafranks662/canvas-qti-to-moodle-xml#readme) | Convert a Canvas ZIP, import the bank and review multiple-response items. | Replay answers against the bank actually exported back out of Moodle. |
| [Canvas IMS Content Package](https://github.com/dthies/moodle-qformat_canvasimscp#readme) and [Canvas XML importer](https://github.com/dthies/moodle-qformat_canvas#readme) | Install Moodle plugins to extract and import Canvas questions. | Compare accepted questions with the original for every choice combination. |
| [Canvas Uplifter](https://github.com/verzog/moodle-tool_canvasuplifter#readme) | Analyse a cartridge, build Moodle course content and review import warnings. | Locate the specific mixed selection whose score changed after the build. |
| [GIFT Checker](https://github.com/TadashiNakai/gift-checker#readme) | Practise questions and inspect partial credit in a GIFT file. | Compare two exports in the original Canvas and Moodle formats. |
| [Moodler](https://github.com/rendicahya/moodler#readme) | Edit, preview and review a Moodle bank and check for question-writing issues. | Detect drift automatically when answer order changes and the intended answer still scores 100%. |

## How to interpret the exports

1. Use a [Canvas quiz export](https://community.instructure.com/en/instructure/kb/articles/661027-how-do-i-export-quiz-content-from-a-course)
   of known **Classic Quizzes** origin. Pick the XML with the
   [assessment section](https://github.com/instructure/canvas-lms/blob/1c9f0bb8013ed69c4f2efe11fd483025469b7e6c/lib/cc/qti/qti_generator.rb#L277-L318)
   and [item metadata](https://github.com/instructure/canvas-lms/blob/1c9f0bb8013ed69c4f2efe11fd483025469b7e6c/lib/cc/qti/qti_items.rb#L106-L149).
   Instructure's
   [exporter](https://github.com/instructure/canvas-lms/blob/1c9f0bb8013ed69c4f2efe11fd483025469b7e6c/lib/cc/qti/qti_items.rb#L304-L336)
   writes one condition for the complete answer key. That condition by itself
   does not encode the partial-credit policy. Other QTI producers can use
   similar markup with different policies. Confirm the origin before running.
2. For Classic multiple answers, divide the number of selected correct choices
   minus selected distractors by the number of correct choices, with a floor of
   zero. See the [instructor guide](https://community.instructure.com/en/instructure/kb/articles/661005-how-do-i-create-a-multiple-answers-quiz-question),
   [answer counting](https://github.com/instructure/canvas-lms/blob/1c9f0bb8013ed69c4f2efe11fd483025469b7e6c/app/models/quizzes/quiz_question/multiple_answers_question.rb#L21-L57)
   and [score and correctness](https://github.com/instructure/canvas-lms/blob/1c9f0bb8013ed69c4f2efe11fd483025469b7e6c/app/models/quizzes/quiz_question/user_answer.rb#L38-L79).
3. [Export the imported questions](https://docs.moodle.org/405/en/Export_questions)
   as [Moodle XML](https://docs.moodle.org/405/en/Moodle_XML_format#Multiple_choice).
   Moodle 4.5 reads [percentages](https://github.com/moodle/moodle/blob/MOODLE_405_STABLE/question/format/xml/format.php#L302-L310).
   The [single-answer grader](https://github.com/moodle/moodle/blob/MOODLE_405_STABLE/question/type/multichoice/question.php#L311-L319)
   returns the selected fraction, including a possible negative penalty. The
   [multiple-answer grader](https://github.com/moodle/moodle/blob/MOODLE_405_STABLE/question/type/multichoice/question.php#L532-L541)
   limits the sum to 0–1. Moodle applies
   [thresholds for correctness](https://github.com/moodle/moodle/blob/MOODLE_405_STABLE/question/engine/states.php#L225-L234).
   See [Moodle's guide](https://docs.moodle.org/405/en/Multiple_Choice_question_type)
   for how quiz behaviour can affect negative grades. This comparison targets
   one response at question level, before attempt or gradebook adjustments.

These references define the model. The examples and tests use invented data.
No running LMS, live import, student attempt or course data was used to validate them.
