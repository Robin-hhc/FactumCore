---
id: tx-profile1-queue-admission
doc_ref:
- doc_id: doc-40fcb0554e0d20fe7f2c
  section: 发送队列的独立准入
- doc_id: doc-1cc2362f9e162cc414b5
  page_start: 1
  page_end: 1
code_ref:
- code_id: code-6751eb20877a59487482
  line_start: 40
  line_end: 43
  symbol: admit_v1
  evidence_version: fc-code-lines-v1:sha256:8de0a2d059d49b7bf13b115724e97c8c43929b25bf8816a58297ce606604ceb5:eyJzZWxlY3RlZExpbmVDb3VudCI6NCwiZmlyc3RTZWxlY3RlZExpbmVIYXNoIjoiZTM3ZmU0Nzc4MWMwNzRjNTEyNTZkMTM4NjU2MTEwOTEwN2I5YmZkOTRhZDE1NTk2NGJjNDBjYjQyNThmY2RkYyIsImxhc3RTZWxlY3RlZExpbmVIYXNoIjoiNDEyY2EzNDVjY2Y3NWJmOWMwODA2YmNlNjk1YmU4ZGU4MDhiNzk5ODQyNTFhN2E1NGQyMDJjZjYxMDFkZDQ1MSIsInByZWNlZGluZ0NvbnRleHRMaW5lQ291bnQiOjMsInByZWNlZGluZ0NvbnRleHRIYXNoIjoiOWVhYmQxYTBlYzU3OWIwOWFkMmZiNTY5MGVlN2Q1NDcyMmJhMTkxM2Q0ZWQ3ZGIwYTZhZGViM2RiNTg5NDEwNSIsImZvbGxvd2luZ0NvbnRleHRMaW5lQ291bnQiOjMsImZvbGxvd2luZ0NvbnRleHRIYXNoIjoiMDRmMTk2OTA0MDA0NWFmNTQ1NDNkYzc5ZTE0MDIzNzJiOTBkMTg0MmNhZWVhMGFiYjc4ZDVkMTdhNWQwNDc1ZSJ9
- code_id: code-6751eb20877a59487482
  line_start: 7
  line_end: 7
  selector:
    kind: macro
    name: QUEUE_CAPACITY_V1
  evidence_version: fc-code-lines-v1:sha256:759b74711d469ffadff046f70b69ff704ef1ebd414fbc6e4b26d17ad9613d40b:eyJzZWxlY3RlZExpbmVDb3VudCI6MSwiZmlyc3RTZWxlY3RlZExpbmVIYXNoIjoiNzU5Yjc0NzExZDQ2OWZmYWRmZjA0NmY3MGI2OWZmNzA0ZWYxZWJkNDE0ZmJjNmU0YjI2ZDE3YWQ5NjEzZDQwYiIsImxhc3RTZWxlY3RlZExpbmVIYXNoIjoiNzU5Yjc0NzExZDQ2OWZmYWRmZjA0NmY3MGI2OWZmNzA0ZWYxZWJkNDE0ZmJjNmU0YjI2ZDE3YWQ5NjEzZDQwYiIsInByZWNlZGluZ0NvbnRleHRMaW5lQ291bnQiOjMsInByZWNlZGluZ0NvbnRleHRIYXNoIjoiYTlkZDQwODA3OGRiNDM4NDNiMTQ4ZTU2Nzg5NTRhYTY5ZjIzMGEzNzY2NDJhOTEyZDEwOTFhNmM2Yjc3MTZlMyIsImZvbGxvd2luZ0NvbnRleHRMaW5lQ291bnQiOjMsImZvbGxvd2luZ0NvbnRleHRIYXNoIjoiMGM0NWM0OWNhNjFiYTcyNzhjOTU2NjE5NDdhMDBjMzRhNzU1NjZmYzg3ZTkxZmVkZjU5YzJjNDg5N2ZiNGE5NSJ9
tags: []
lifecycle: stable
---
# Profile 1 本机发送队列准入

手册 1.0 限定 profile=1。本机队列只有已用槽位小于 64 才准入：63 允许，64 拒绝。源码 code-6751eb20877a59487482 的 admit_v1 与 QUEUE_CAPACITY_V1 静态支持此边界。

此接口不等待对端确认，也没有低水位恢复锁存；不能由空闲槽位推断对端不 busy。对端状态由[独立 busy 握手](../concepts/protocols/tx-profile1-peer-busy.md)处理。此处不证明实际入队或硬件行为。

版本 2.0 将 admit_v1 保留为 Profile 1 历史兼容入口，不作为 Profile 2 推荐接口；Profile 2 使用[统一队列水位控制](tx-profile2-queue-watermark.md)。
