# 定时运行

DSH: first read [dsh-host-runtime.md](dsh-host-runtime.md) for scheduler readback, state isolation and tool mapping. It replaces Codex-specific host behavior.

读取当前任务 ID、实际计划、绑定的 track 和任务记忆。用 `python scripts/watch.py inspect "TITLE"` 定位已有记录，按当前请求核对作品、季和集数范围。记录已删除就结束。

## 检索与交付

- 只查或只取磁力直接走 [search-flow.md](search-flow.md) 的只读检索。已有挂起操作、下载客户端离线均不影响取磁力。定时只查也可传入调度上下文按规则补查，交互查询用 `close --interactive` 收尾。
- 下载交付按原 hash 自动接续挂起操作。补记成功即结束本轮，客户端确认没有该资源则继续正常检索。已完结的条目仅处理 [完结清理](completion.md)，最终集已交付而完结证据待核实时仅核验该证据。
- 常规检查按实际每周规则运行 `scheduled_watch.py gate --rrule RULE`，补查另传已保存的 `--due-at TIME`。提前几分钟触发时按返回的 wait_seconds 等到应查时刻，等待不消耗次数。
- 周更下载用 `search_flow.py start --enqueue-qbittorrent --schedule-context -`，连同绑定的 `--track-id`、`--intent latest_regular`、查询别名和质量参数提交。窗口字段见 [有限补查](scheduled-retry.md)。把返回的 run 路径记入本窗口，继续执行 details、finish。
- 从本轮完整列表与候选详情确认最新已发布的正片。默认每集 1–2 GiB、允许向上兼容、中文软偏好。每轮最多交付一个资源，以匹配 hash 的接受回执和已提交的本地进度判定成功。

## 收尾

资源未更新、未达条件或详情仍缺失，调用 `close --run RUN --status STATUS --reason REASON`。例如有第 9 集上传、编号仍待核实，用 `latest_unresolved`；实际请求失败用 `search_incomplete`。脚本返回补查计划后按 [有限补查](scheduled-retry.md) 更新原任务。本窗口没有新发布证据时，上周已处理的集数仍属未更新。

补查中成功交付、接续成功或次数耗尽时，按已保存的常规时间恢复同一任务。宿主确认后记录结果。

有可核实的交付、补查安排或耗尽、完结或需要处理的问题时，简短报告实际结果。正常收尾由 finish 或 close 清理本轮目录。
