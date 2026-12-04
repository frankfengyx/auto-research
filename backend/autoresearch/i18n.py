"""Localize application-owned text at creation time; never rewrite research history."""
from __future__ import annotations

from typing import Literal

Language = Literal["zh", "en"]

# Chinese source strings are stable catalog keys. Model/user content is not translated.
EN = {
    "项目不存在": "Project not found",
    "记录不存在": "Record not found",
    "文件不存在": "File not found",
    "mode须为collaborative或autonomous": "mode must be collaborative or autonomous",
    "项目名称不能为空": "Project name cannot be empty",
    "消息不能为空": "Message cannot be empty",
    "当前步骤运行中，先暂停并等待步骤结束后再添加资料，避免修改正在读取的输入": "A step is running. Pause and wait for it to finish before adding references, so its inputs remain unchanged.",
    "每次最多上传20个文件": "Upload at most 20 files at a time",
    "文件名无效": "Invalid filename",
    "单文件最大20MB": "Each file must be no larger than 20 MB",
    "上传期间项目已开始运行，请在当前步骤结束后重试": "The project started running during the upload. Retry after the current step finishes.",
    "文件过大，请下载查看": "This file is too large to preview. Download it to view.",
    "文件超过2MB，请下载查看完整内容。": "This file exceeds 2 MB. Download it to view the full content.",
    "项目已有运行中的任务": "This project already has an active task",
    "决定不存在": "Decision not found",
    "当前步骤尚未退出，不能重复启动": "The current step has not exited; it cannot be started again",
    "action须为pause、resume或cancel": "action must be pause, resume, or cancel",
    "项目目录不能是符号链接": "The project directory cannot be a symbolic link",
    "文件路径超出项目范围": "The file path is outside the project",
    "无效文件路径": "Invalid file path",
    "不允许读取符号链接产物": "Symbolic-link artifacts cannot be read",
    "此决定已处理或已过期，请使用当前计划的决定": "This decision was already handled or has expired. Use the decision for the current plan.",
    "无效选项": "Invalid option",
    "这个项目已创建。上传资料并描述你想研究的问题；我会先区分问答、方案探索与实验请求。": "Your project is ready. Upload references and describe your research question; I will first distinguish questions, exploration, and requests to run experiments. ",
    "你选择了有界自主推进：在本项目调用与时间上限内，可自主选择方向并进入实验。": "You selected bounded autonomous work: I can select a direction and run experiments within the project's call and time limits.",
    "关键节点协作模式会等待你选择方向，并在扩大实验前确认。": "Collaborative mode waits for your direction choice and asks before expanding experiments.",
    "这是演示项目，消息已保存在本地，但不会调用Codex或执行实验。请创建真实项目来运行研究。": "This is a demo project. Your message was saved locally, but it will not call Codex or run experiments. Create a real project to start research.",
    "当前状态：{status}；阶段：{stage}；已使用 {used}/{maximum} 次agent调用。详细运行与证据可在左侧查看。": "Current status: {status}; stage: {stage}; agent calls used: {used}/{maximum}. Inspect runs and evidence in the sidebar.",
    "已保存{count}份原始资料。资料内容仅作研究证据；请在聊天中说明如何使用。原计划中的待答决定已过期。": "Saved {count} original reference file(s). Their contents are research evidence; describe how to use them in chat. Pending decisions from the previous plan have expired.",
    "选择：{label}": "Selected: {label}",
    "演示选择已保存。这不会执行实验或调用Codex。": "Your demo selection was saved. It will not run experiments or call Codex.",
    "已暂停后续调度。当前步骤会继续到本轮结束。": "Later steps are paused. The current step will finish its turn.",
    "已暂停；资料与检查点已保存。": "Paused. References and checkpoints are saved.",
    "正在请求中断当前agent，等待运行器确认退出。已有产物保留。": "Requesting interruption of the current agent and waiting for the runner to exit. Existing artifacts are preserved.",
    "演示项目已恢复显示，不会执行任务。": "The demo project is active again. No tasks will run.",
    "用户要求继续。请先核对已有产物和中断任务，不重复执行无法确认状态的实验；若需要重试须说明理由并形成新的可检查计划。": "The user requested continuation. First inspect existing artifacts and interrupted runs. Do not repeat experiments whose execution state is uncertain; explain any required retry and create a new inspectable plan.",
    "用户希望继续，请结合历史进展提出下一步。": "The user wants to continue. Propose the next step based on the research history.",
    "服务重启，原运行是否完成尚未确认；不会自动重跑。": "The service restarted. Completion of the previous run is unconfirmed; it will not be replayed automatically.",
    "服务已恢复。原任务标记为中断，未自动重跑；继续时会先核对历史产物。": "The service recovered. Previous work is marked interrupted and was not replayed; continuation will first inspect existing artifacts.",
    "发现中断任务，等待用户继续": "An interrupted task was found; waiting for the user to continue",
    "用户新消息开启新的有界批次：最多{steps}次调用、{minutes}分钟累计执行；历史账本保留": "The new request starts a bounded batch: at most {steps} calls and {minutes} minutes of cumulative execution. Research history is preserved.",
    "已保存这条消息。当前步骤继续完成，后续步骤已暂停；点击继续后主助手会先处理你的新要求。": "Your message was saved. The current step will finish, and later steps are paused. On resume, the lead assistant will first address your new request.",
    "研究方向与最小验证计划": "Research directions and pilot plan",
    "待检验假设": "Hypothesis to test",
    "最小验证": "Pilot experiment",
    "依据资料": "Supporting references",
    "尚未关联原始资料；复核时需要确认现有信息是否足够开展最小验证。": "No original references are linked yet. Review must establish whether the available information supports a pilot experiment.",
    "本轮采用的历史": "History used in this batch",
    "运行": "run",
    "这些是待验证的研究方案；计划复核通过不等于实验已经执行或假设成立。": "These plans remain untested. Passing a plan review does not mean an experiment ran or a hypothesis was supported.",
    "工作目录含不允许的资料符号链接": "The workspace contains a disallowed reference symbolic link",
    "工作目录含不允许的产物符号链接": "The workspace contains a disallowed artifact symbolic link",
    "已达到本批次 agent 调用上限。已有产物保留；在聊天中明确下一步可启动新的有界批次。": "This batch reached its agent-call limit. Existing artifacts are preserved. Specify the next step in chat to start a new bounded batch.",
    "已达到累计执行时间上限，未启动新任务。": "The cumulative execution-time limit was reached. No new task was started.",
    "{role} 开始 {stage}": "{role} started {stage}",
    "主助手正在整理资料与下一步。": "The lead assistant is reviewing references and planning the next step.",
    "复核助手正在独立检查本轮证据。": "The reviewer is independently inspecting the evidence for this batch.",
    "工作助手开始执行本轮有界实验。": "The worker is starting this batch's bounded experiment.",
    "模型连接暂时中断，正在重试{retry}。当前工作记录已保留。": "The model connection was interrupted. Retrying{retry}. Current work records are preserved.",
    "（第{retry}次）": " (attempt {retry})",
    "模型已恢复响应，正在整理本轮结果。": "The model is responding again and preparing this step's results.",
    "agent 结构化输出无效，原始输出已保存；未继续调度：{error}": "The agent's structured output was invalid. Raw output was saved and scheduling stopped: {error}",
    "步骤完成": "Step completed",
    "用户已修订需求；本轮输出保留为旧版本，未据此继续调度": "The user revised the request. This output was retained as an older version and was not used to schedule further work.",
    "服务停止，状态待核对": "The service stopped; execution state needs inspection",
    "已请求取消当前 agent；独立外部作业不在本原型管理范围内": "Cancellation was requested for the current agent. Independent external jobs are outside this prototype's management scope.",
    "对象字段与约定不符": "Object fields do not match the schema",
    "应为数组": "Expected an array",
    "应为文本": "Expected text",
    "应为布尔值": "Expected a boolean",
    "未知动作或状态": "Unknown action or status",
    "实验返回了越界证据路径": "The experiment returned an out-of-bounds evidence path",
    "实验声称的证据文件不存在：{name}": "The claimed evidence file does not exist: {name}",
    "证据文件超过10MB原型限制": "The evidence file exceeds the prototype's 10 MB limit",
    "当前步骤已结束，后续调度已暂停。": "The current step finished. Later steps are paused.",
    "计划引用了不存在的历史记录": "The plan references a history record that does not exist",
    "研究动作缺少可检查的idea与pilot计划": "The research action is missing an inspectable idea and pilot plan",
    "候选ID为空或重复": "Candidate IDs are empty or duplicated",
    "候选引用了不存在的资料": "A candidate references a source that does not exist",
    "计划独立复核": "Independent plan review",
    "计划有待解决的问题，未启动实验。请在聊天中补充资料或修改方案。": "The plan has unresolved issues. No experiment was started. Add information or revise the plan in chat.",
    "选择一个方向，开始最小验证": "Choose a direction for the pilot experiment",
    "选择即授权该候选描述的有界pilot；其余候选保留。": "Your choice authorizes the bounded pilot described by that candidate. Other candidates remain available.",
    "暂缓": "Defer",
    "保留计划，暂不执行实验": "Keep the plan without running experiments yet",
    "（未提交可检查的原始文件，状态降为证据不足。）": " (No inspectable source files were submitted; the outcome was downgraded to insufficient evidence.)",
    "最小验证结果": "Pilot results",
    "完整实验结果": "Full experiment results",
    "实验独立复核": "Independent experiment review",
    "本批次剩余{calls}次agent调用、约{minutes:.1f}分钟累计执行时间。": "This batch has {calls} agent calls and about {minutes:.1f} minutes of cumulative execution remaining.",
    "是否按现有协议扩大实验？": "Expand the experiment under the existing protocol?",
    "最小验证已完成并复核。既定方案：\n{plan}\n\n{budget}\n保持同一基线、数据划分与指标，不支持后台长训练。也可以直接整理当前报告。": "The pilot is complete and reviewed. Selected plan:\n{plan}\n\n{budget}\nKeep the same baseline, data split, and metrics. Background long-running training is unsupported. You can also prepare a report from the current evidence.",
    "执行完整实验": "Run the full experiment",
    "按既定协议继续，保持相同评价约束": "Continue under the existing protocol and evaluation constraints",
    "先整理报告": "Prepare a report now",
    "基于现有pilot证据形成有限结论": "Draw scoped conclusions from the existing pilot evidence",
    "保留检查点": "Keep the checkpoint",
    "研究阶段报告": "Research progress report",
    "未知持久流程阶段：{step}": "Unknown persisted workflow stage: {step}",
    "调度已停止，已有产物保留": "Scheduling stopped; existing artifacts are preserved",
    "本轮已停止：{error}\n已有产物与运行记录已保留；继续时先核对状态，不自动重跑失败实验。": "This batch stopped: {error}\nArtifacts and run records are preserved. Continuation will inspect their state before proceeding; failed experiments are not replayed automatically.",
    "本轮停止与恢复说明": "Batch interruption and recovery notes",
    "本轮未完成：{error}\n\n已保留原始运行记录和产物。这是工程/预算状态，不代表研究假设被证伪。继续前须核对既有证据，不自动重复实验。": "This batch did not finish: {error}\n\nOriginal run records and artifacts are preserved. This is an engineering or budget status, not a scientific refutation. Inspect existing evidence before continuing; experiments are not repeated automatically.",
    "演示 · 上下文读取研究": "Demo · Context retrieval research",
    "比较依赖感知上下文读取与固定截断。这是虚构示例，没有运行实验。": "Compare dependency-aware context retrieval with fixed truncation. This is a fictional example; no experiments ran.",
    "演示：已准备候选与计划（未调用模型）": "Demo: candidates and plans prepared (no model calls)",
    "演示：候选方案比较": "Demo: candidate comparison",
    "这是可检查的演示：左侧按阶段找产物，右侧查看内容，中央继续讨论。候选与复核均为预置示例，未读取你的资料、未调用Codex、未执行实验。": "This inspectable demo groups artifacts by stage on the left, opens content on the right, and keeps discussion in the center. Candidates and reviews are preset examples. Your references were not read, Codex was not called, and no experiments ran.",
    "演示：选择最小验证方向": "Demo: choose a pilot direction",
    "点击仅演示持久化决策，不会执行研究。": "Clicking only demonstrates saved decisions. It will not execute research.",
    "依赖感知读取": "Dependency-aware retrieval",
    "比较跨文件任务的读取量与解决率": "Compare context usage and solve rates on cross-file tasks",
    "失败后增量读取": "Incremental retrieval after failure",
    "在固定预算内逐步补充文件": "Add files incrementally within a fixed budget",
}

DEMO_PLAN_ZH = """# 演示数据 · 未执行实验

研究问题：在相同模型与任务下，依赖感知读取是否减少无效上下文？

| 候选 | 最小验证 | 未解决问题 |
|---|---|---|
| 依赖感知读取 | 选取少量跨文件任务，与固定窗口比较 | benchmark和预算尚未指定 |
| 失败后增量读取 | 对失败任务逐步补充文件 | 需定义公平的总token上限 |

这些是假设与界面样例，不是研究结果。"""
EN[DEMO_PLAN_ZH] = """# Demo data · No experiments executed

Research question: with the same model and tasks, can dependency-aware retrieval reduce irrelevant context?

| Candidate | Pilot experiment | Open issue |
|---|---|---|
| Dependency-aware retrieval | Compare a small set of cross-file tasks against a fixed context window | Benchmark and budget are unspecified |
| Incremental retrieval after failure | Add files incrementally for failed tasks | A fair total token budget must be defined |

These are hypotheses and interface examples, not research results."""


def translate(language: str, text: str, **values) -> str:
    result = EN.get(text, text) if language == "en" else text
    return result.format(**values) if values else result


def request_language(header: str | None) -> Language:
    """Respect the highest-priority supported Accept-Language entry."""
    choices = []
    for index, item in enumerate((header or "zh").split(",")):
        pieces = item.strip().lower().split(";")
        base = pieces[0].split("-")[0]
        quality = 1.0
        for param in pieces[1:]:
            if param.strip().startswith("q="):
                try:
                    quality = float(param.strip()[2:])
                except ValueError:
                    quality = 0
        if base in ("zh", "en") and quality > 0:
            choices.append((quality, -index, base))
    return max(choices)[2] if choices else "zh"
