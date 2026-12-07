# SDD 交付件

本目录保存 SDD 流程产生的交付件，每个特性使用一层目录。`<feature>` 是可变特性名，不是固定目录名。

```text
docs-raw/codespec/<feature>/
  sdd/
    delta-design.md
    delta-spec.md
  其他交付件
```

入库与巡检扫描仅选择 `docs-raw/codespec/<feature>/sdd/delta-design.md` 和 `docs-raw/codespec/<feature>/sdd/delta-spec.md`。其他位置或名称的文件可原样保留，但不作为扫描入库候选。`README.md` 等目录说明仍按普通规则跳过。

这两份文档提供需求和设计依据，不证明当前代码已经实现。入库时按实际内容提炼知识，涉及实现结论时另核对代码证据。
