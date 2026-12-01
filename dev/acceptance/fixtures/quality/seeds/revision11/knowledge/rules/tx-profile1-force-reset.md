---
id: tx-profile1-force-reset
doc_ref:
- doc_id: doc-40fcb0554e0d20fe7f2c
  section: Profile 1 的强制复位入口
- doc_id: doc-1cc2362f9e162cc414b5
  page_start: 2
  page_end: 2
code_ref:
- code_id: code-6751eb20877a59487482
  line_start: 96
  line_end: 99
  symbol: force_reset_v1
  evidence_version: fc-code-lines-v1:sha256:9312ea6fd91ec4895c2874c6549b7ff85b3696cd01e34584741d2126d0c870e0:eyJzZWxlY3RlZExpbmVDb3VudCI6NCwiZmlyc3RTZWxlY3RlZExpbmVIYXNoIjoiYmI5MjBiMzI4NmZmOGQyZjBmYzIwOWNhNzNmYjdmOTljYjkxNGUzOTk5ODZlY2QyM2VkM2JkNTIyOWY0M2QyNCIsImxhc3RTZWxlY3RlZExpbmVIYXNoIjoiNDEyY2EzNDVjY2Y3NWJmOWMwODA2YmNlNjk1YmU4ZGU4MDhiNzk5ODQyNTFhN2E1NGQyMDJjZjYxMDFkZDQ1MSIsInByZWNlZGluZ0NvbnRleHRMaW5lQ291bnQiOjMsInByZWNlZGluZ0NvbnRleHRIYXNoIjoiMTQyN2YyYjI1YmQ2ZWUyNzc1ZGE3ZDVmMTJkYmI5ZWIyZTFiMjRlYmM4MjBhOGM1YjE1NzYzNDI5M2I0NTFkNyIsImZvbGxvd2luZ0NvbnRleHRMaW5lQ291bnQiOjMsImZvbGxvd2luZ0NvbnRleHRIYXNoIjoiNGNhN2MyODdkMmMyYmYyMTc0ZjM5MjdlZGYxMmJhODYwMDlhNDJlMDczN2U0YTk4YWMxNTIzM2Q1MTM5ZWE1MyJ9
tags: []
lifecycle: deprecated
---
# Profile 1 强制复位许可（已退出支持）

手册 1.0 规定 force_reset_v1(1) 返回 true 表示该业务入口在 Profile 1 被允许。源码 code-6751eb20877a59487482 的 force_reset_v1 对其他 profile 返回 false。返回值仅表示接口许可，并非硬件电气复位成功的证据；它与[旧版恢复事务](../concepts/flows/tx-profile1-recovery-record.md)职责不同，不能互相推导执行结果。

版本 2.0 仅支持 Profile 2 配置，独立强制复位业务入口整体退出支持，保留兼容实现不代表继续支持。force_reset_v1(2) 返回 false；当前替代入口为[Profile 2 恢复控制](../concepts/flows/tx-profile2-recovery-control.md)，不能将其描述为强制复位成功。退出支持依据文档，函数仅支持许可返回条件。
