# 有限补查

DSH: first read [dsh-host-runtime.md](dsh-host-runtime.md) for scheduler readback, state isolation and tool mapping. It replaces Codex-specific host behavior.

同一任务、同一常规窗口内，首次检查为 0，每次距实际检查 4 小时，最多补查 3 次，可跨午夜，最晚到下一常规检查前。成功、次数耗尽或本轮无需再查时，恢复原常规计划。

1. 从宿主取得当前任务 ID 与实际规则，确认任务仍启用且目标是当前绑定的 track。首次保存常规规则，新窗口从常规时点开始，同一窗口重入沿用原次数。向 `search_flow.py start --schedule-context -` 传入 `automation_id`、`regular_rrule`、`current_rrule`、`timezone`、`window_start` 和 `attempt`，track 走 `--track-id`。
2. 未更新、无合格资源、详情暂缺、临时文件访问或网络故障都用同一补查预算。明确取消授权、确认停播或作品身份确有冲突时结束本窗口。本地缓存写入受限时检索会改用系统临时目录。下载提交可能已被接受时，交付流程按原 hash 自动接续。
3. 负向 close 返回 `schedule_pending` 和 `plan`。把计划存入任务记忆，依 `desired_rrule` 用 `schedule_edit` 改同一 ID 的时间，保留其他配置。当前计划已符合时可直接收尾。若调用超时或结果不明，读回原任务确认实际规则；遇到用户暂停、改时或更换目标，遵照最新安排。
4. 宿主确认后，向原 close 加 `--schedule-applied` 完成本轮，并保存调度结果、下一检查时间和次数。若已中断，依据本任务记忆的 run 和计划接续。调度尚未确认时保留本轮信息并报告。没有 run 时直接用已有 plan 更新任务并保存结果。若记忆无法保存，保留或恢复常规时间并报告。

独立计算可用 `python scripts/scheduled_watch.py plan --input -`，传入同样的窗口字段、实际 `now` 和 `outcome`。成功交付另传 `accepted_and_committed=true`。本轮已处理须有本窗口的发布证据。定时只查或只取磁力也可使用同一补查窗口，启动时省略 `--enqueue-qbittorrent`。
