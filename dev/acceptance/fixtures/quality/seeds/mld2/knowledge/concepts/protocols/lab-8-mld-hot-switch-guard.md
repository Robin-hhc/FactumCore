---
id: lab-8-mld-hot-switch-guard
doc_ref:
  - doc_id: doc-dc2527b78e617d990728
    line_start: 1
    line_end: 17
code_ref: []
card_ref:
  - card_id: lab-7-mld-link-group-registration
tags: [Wi-Fi 8, MLD, HSG, LAB-8]
lifecycle: stable
---
# LAB-8 实验配置：MLD 热切换保护

LAB-8 1.0 的热切换保护（Hot Switch Guard，HSG）是可单独启用的扩展，负责多链路设备运行期间的链路切换。它是合成协议，仅适用于实验配置，不属于 IEEE 标准。

## 模块边界

首次建组仍遵循 LAB-7 第 2、3 条的 LGR 登记流程；登记的条件、组句柄和登记代次参见关联的 LAB-7 登记卡。HSG 不修改登记服务，也不允许重新分配组句柄。LAB-7 和 LAB-8 分别依据各自 1.0 版本解释。

## 切换准入

只有同时满足 HSG 已开启、组状态为 READY，且请求中的组句柄和登记代次均与当前登记结果一致，才可进入保护窗口。任一条件不满足时，拒绝本次保护请求，不发送保护帧，也不改变登记状态。

## 保护窗口与回退

发出 GUARD-REQ 后等待 12 ms；只有收到匹配本次切换的 GUARD-ACK，才允许切到目标链路。保护超时时保持原链路，不重发 GUARD-REQ，也不触发重新登记。

未启用 HSG 的设备沿用原有切换流程；LAB-8 未规定该流程的超时值。

## 版本与产品支持边界

上述规则来自 LAB-8 1.0 的实验配置，名称、消息和数值均不代表 IEEE 标准要求。原文没有提供产品实现或实测证据，产品支持情况未知。

## 证据

依据来源 doc-dc2527b78e617d990728 的 LAB-8 1.0 第 1 至 3 条，分别规定模块边界、切换准入及保护窗口与回退。
