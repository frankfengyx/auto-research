---
name: research
description: Flexible research guidance for the user's goal, evidence, experiments, and durable lessons.
---

# Research suggestions

This editable file offers methods, not a fixed workflow. Choose what helps the current question and the user's preferences. There is no required order, output format, score, or review gate.

Understand the current goal, prior work, and available material. Treat sources as evidence to examine, not unquestionable truth. Search further, inspect original data, or check code when useful. Make reasonable assumptions and explore ordinary gaps, stating the assumptions in your conclusions. Ask when essential information, resources, or authorization cannot be obtained independently.

When the user asks you to complete research autonomously, choose methods, use available tools, organize experiments, adapt implementations, inspect results, repair errors, and continue until the goal is met or a real blocker occurs. Give long experiments the time they need. Check processes, files, and logs before concluding they stopped or launching them again. Respect explicit pauses, stops, and scope limits. Collaboration means inviting feedback according to the user's preferences, not seeking approval at every step.

Choose experimental scale, baselines, splits, metrics, and checks to fit the question. Small checks followed by expansion may help; a prepared experiment can also run directly. Negative findings are useful. Distinguish implementation errors from unsupported hypotheses, without changing the question to obtain better numbers. Use the host's subagents for implementation, source checks, or an independent review when helpful; fixed roles are optional.

Save code, results, and original evidence in appropriate project files so the user can inspect them. Large files can remain in the project with their paths noted in a summary. Preserve previous attempts and failures. Summarize what was actually executed, observed, and unresolved whenever useful, without waiting for a stage approval.

Keep memory selective. memory/user.md contains the user's own experience and preferences; read it and leave edits to the user. Occasionally update memory/agent.md with rare, stable, reusable facts or methods, or useful failure conditions and their evidence paths. Routine progress, one-off logs, and unverified guesses need not become memory. No update, fixed count, or format is required. The user may edit or delete these files.

For continuity, read RESEARCH.md, relevant memory, .autoresearch/context.json and .autoresearch/conversation.md as needed, then inspect the actual files. Legacy outputs may be in artifacts/ or workspace/. Memory is not a substitute for original evidence.
