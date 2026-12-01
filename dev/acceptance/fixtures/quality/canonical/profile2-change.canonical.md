# TX Profile 2 接口改版说明

版本：2.0；生效配置：运行参数 profile=2；本版替代 TX Profile 1 手册中明确列出的相关接口职责。代码工作区 `tx_runtime.c` 同时保留了兼容实现，但不能因此继续把 Profile 1 入口作为 Profile 2 的推荐接口。

关联资料：`profile2-parameters.xlsx` 的 Limits 工作表为参数及单位对照，Boundaries 工作表列明边界实例。旧设计和旧适用范围见 `baseline-handbook.docx`。温度校准与诊断日志两个通用主题不属于本次改版范围，仍以原手册的独立通用规范为准；本文不为它们增加新的适用条件或参数。

## 数据帧重试次数改版，终止条件保持

Profile 2 将数据帧的额外重试上限从 3 次改为 4 次；初次发送仍不计入该数。`completed_retries` 为 0、1、2、3 时允许下一次重试，达到 4 后终止。源码要求同时核对 `retry_allowed()` 中的 profile 分支与 `TX_RETRY_LIMIT_V2`；Profile 1 的历史上限仍由 `TX_RETRY_LIMIT_V1` 保留。

等待时间仍为 10 ms，由 `retry_backoff_ms()` 和 `TX_BACKOFF_MS` 决定。控制帧不重试、用户取消立即停止、不可重试错误立即停止这三个条件均保持，不能因为上限提高而丢掉这些条件。参数表中的 retry_limit 的单位是“额外重试次数”，不是“发送总次数”。

## 统一队列水位控制替代独立准入与 busy 确认

Profile 2 不再把本机准入和对端 busy 确认作为独立控制步骤。业务只暴露一个水位锁存状态，由 `queue_gate_v2()` 与 `queue_on_drain_v2()` 共同维护。

对数据帧：已用槽位达到或超过 64 时设置 paused 并拒绝；降到或低于 32 时清除 paused 并允许；33 至 63 之间保留此前锁存状态。因此从未暂停的 63 可以允许，而从 64 回落到 63 仍应拒绝，不能仅用单次槽位比较替代完整机制。两个阈值分别在 `QUEUE_PAUSE_HIGH_V2`、`QUEUE_RESUME_LOW_V2` 定义。

控制帧可直接通过 `queue_gate_v2()`，但这个豁免不清除 paused 状态，也不使后续数据帧自动恢复。`queue_on_drain_v2()` 在低水位边界负责恢复。

原 `admit_v1()` 和 `peer_busy_v1()` 仅保留为 Profile 1 历史兼容入口。Profile 2 不执行 80 ms busy 确认等待。迁移时，原来的两个独立职责应作为一个完整的统一水位机制理解，同时保留旧版两个机制的区别和适用范围，避免继续推荐被替代的独立入口。

## 恢复控制和事件统计成为独立职责

Profile 2 不再通过 `recover_and_record_v1()` 将恢复与记账绑定成一次事务。

恢复控制由 `recovery_start_v2()` 和 `recovery_step_v2()` 提供：start 进入 RECOVERY_WAIT 并记下时刻；step 只有在仍处于 WAIT 且已等待至少 10 ms 时，才转为 RECOVERY_RUNNING 并返回 true；不足 10 ms 或不在 WAIT 状态返回 false。退避仍取 `TX_BACKOFF_MS`。这两个控制接口不隐式修改事件计数。

事件统计由 `recovery_record_v2()` 和 `recovery_snapshot_v2()` 提供。STARTED 只增加 started；SUCCEEDED 只增加 succeeded；TIMED_OUT 只增加 timed_out。snapshot 返回当前计数副本；读取快照不会发起恢复、清空计数或把超时记为成功。统计可以被只读诊断使用，不依赖本轮是否新启动恢复。

调用方需要分别调用控制和统计接口。旧版的“同一恢复入口同时完成结果记账”只保留为 Profile 1 历史说明，不能继续套用于 Profile 2。两组接口可以独立调用，维护者与故障排查入口也不同。

## 发送缓冲区借用与归还

Profile 2 新公开缓冲区所有权契约。调用方持有 OWNER_CALLER 的缓冲区；`tx_buffer_claim_v2()` 只接受非空且 owner 为 CALLER 的对象，成功后转为 OWNER_TRANSPORT。重复 claim 或空指针失败，不得重复借用同一对象。

借出期间调用方不得修改或释放缓冲区。`tx_buffer_complete_v2()` 只有收到 final_completion=true 才归还为 OWNER_CALLER；中间重试不归还，false 也不归还。这里的“归还”不等于函数释放内存，实际释放由重新获得所有权的调用方负责。结论由 claim、complete 两个函数以及 `tx_owner` 的实际状态共同支持，不能仅引用发送入口。

## 强制复位入口整体退出支持

所有本版支持的运行配置都是 Profile 2。`force_reset_v1()` 的独立业务入口整体退出支持，不再作为当前恢复建议；实现对 profile=2 返回 false。替代入口是上述恢复控制接口，不能把它继续描述为等价的“强制复位成功”。

保留这个入口曾适用于 Profile 1 的历史条件和软件许可含义，说明退出支持的原因及替代入口。不要因为保留兼容代码而重新启用旧业务入口，也不要连带撤销温度校准或日志节流等无关知识。
