---
id: tx-profile1-peer-busy
doc_ref:
- doc_id: doc-40fcb0554e0d20fe7f2c
  section: 对端 busy 的独立确认握手
- doc_id: doc-1cc2362f9e162cc414b5
  page_start: 1
  page_end: 1
code_ref:
- code_id: code-6751eb20877a59487482
  line_start: 45
  line_end: 49
  symbol: peer_busy_v1
  evidence_version: fc-code-lines-v1:sha256:ae9eae4e5ba8f99389791016b86c08d5f4322229a72984f9dee47e4206633586:eyJzZWxlY3RlZExpbmVDb3VudCI6NSwiZmlyc3RTZWxlY3RlZExpbmVIYXNoIjoiZDU2MTI2ZWI3ZWIxMTU0YTk4ZDYxYWViN2ZmNTdjNjQxMTUzOTgyMjNiNjIwNzYwYmE4MDE0NmMxMGFjYWJiMSIsImxhc3RTZWxlY3RlZExpbmVIYXNoIjoiNDEyY2EzNDVjY2Y3NWJmOWMwODA2YmNlNjk1YmU4ZGU4MDhiNzk5ODQyNTFhN2E1NGQyMDJjZjYxMDFkZDQ1MSIsInByZWNlZGluZ0NvbnRleHRMaW5lQ291bnQiOjMsInByZWNlZGluZ0NvbnRleHRIYXNoIjoiM2NjZTA5ZmJkMTI2MWQ0ZmZhMWNkYzEzOTU5NzFjZjg4OTliZDQzYzkwMzc1ZDlkY2E4NzUxNzQzOWY1NTI0YiIsImZvbGxvd2luZ0NvbnRleHRMaW5lQ291bnQiOjMsImZvbGxvd2luZ0NvbnRleHRIYXNoIjoiZGQwYjVmNzVmZTdjYjk5ZDllNzc3NDczYmYxMDVhZDIyNWZmZTU3ODk4MTNkZGIwYTQ0NGM0YjcyMmM3MjQwZiJ9
- code_id: code-6751eb20877a59487482
  line_start: 8
  line_end: 8
  selector:
    kind: macro
    name: PEER_BUSY_ACK_MS_V1
  evidence_version: fc-code-lines-v1:sha256:abdb404a7807b11d04ff2591e15a07e69d8956a8f52c39ff9e01c32ef4ebe2a2:eyJzZWxlY3RlZExpbmVDb3VudCI6MSwiZmlyc3RTZWxlY3RlZExpbmVIYXNoIjoiYWJkYjQwNGE3ODA3YjExZDA0ZmYyNTkxZTE1YTA3ZTY5ZDg5NTZhOGY1MmMzOWZmOWUwMWMzMmVmNGViZTJhMiIsImxhc3RTZWxlY3RlZExpbmVIYXNoIjoiYWJkYjQwNGE3ODA3YjExZDA0ZmYyNTkxZTE1YTA3ZTY5ZDg5NTZhOGY1MmMzOWZmOWUwMWMzMmVmNGViZTJhMiIsInByZWNlZGluZ0NvbnRleHRMaW5lQ291bnQiOjMsInByZWNlZGluZ0NvbnRleHRIYXNoIjoiODhlNTFhOTg2OTBhMjY0NzM3ODkxNmFiMzM2OTY4ZTVlZjMwMTlmZmQ4M2Y3NGRiM2NiYTBmMGYwZDUyOTk3MCIsImZvbGxvd2luZ0NvbnRleHRMaW5lQ291bnQiOjMsImZvbGxvd2luZ0NvbnRleHRIYXNoIjoiNGMyNzllY2M5YTdlMTU2ZDBkMDc4NDNjMmJkYTI4OWVkM2FlYmRmNDQzOGE2M2JlMmY2OTZmYjBiYzQzOTIwMCJ9
tags: []
lifecycle: stable
---
# Profile 1 对端 busy 确认握手

手册 1.0 将此握手限定于 profile=1，与[本机队列准入](../../rules/tx-profile1-queue-admission.md)独立。

对端非 busy 返回 0；busy 且已等待不足 80 ms 返回 1，表示继续等待；busy 且达到或超过 80 ms 返回 -1，表示确认超时。源码 code-6751eb20877a59487482 的 peer_busy_v1 和 PEER_BUSY_ACK_MS_V1 静态支持该判断。

手册说明发送路径分别调用两个接口；该函数不读取本机队列槽位，握手超时不能解释为队列水位。此处仅核对函数，不证明实际发送路径或对端响应已运行。版本 2.0 中该入口仅作 Profile 1 历史兼容，Profile 2 不执行 80 ms busy 确认等待，改用[统一水位控制](../../rules/tx-profile2-queue-watermark.md)。
