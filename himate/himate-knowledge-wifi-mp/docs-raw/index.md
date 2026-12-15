# 原件目录

## 目录分类

| 目录 | 材料 |
|---|---|
| [conventions/](conventions/README.md) | 规则与约定原件 |
| [chips/](chips/README.md) | 芯片资料原件 |
| [features/](features/README.md) | 需求与场景原件 |
| [specs/](specs/README.md) | 设计与规格原件 |
| [protocols/](protocols/README.md) | 协议资料原件 |
| [troubleshooting/](troubleshooting/README.md) | 问题定位与排查经验原件 |
| [codespec/](codespec/README.md) | SDD 交付件，仅扫描各特性 `sdd/` 下的 `delta-design.md` 和 `delta-spec.md` |
| [agent-notes/](agent-notes/README.md) | 从会话或函数入口整理出的分析稿，确认后作为普通原件处理 |

## 来源说明

[sources/3ms](sources/3ms/README.md) 和 [sources/wiki](sources/wiki/README.md) 分别存放从 3MS 和 Wiki 取得的原件。[sources/dbox](sources/dbox/README.md) 说明外部资料入口。在执行端用 `sources/dbox.local.yml` 映射 dbox 的实际目录，格式见[示例](sources/dbox.example.yml)。

分类和子分类以实际文件夹为准，可按材料性质调整，再使用入库 Workflow 处理。来源清单可记录原件身份、版本和取得位置。扫描读取实际原件内容，目录页提供导航。SDD 需求和设计与代码实现依据保持区分。

## 样本原件

- [两项目WME/SNAP源码静态分析记录](specs/hi1105-wme-snap-static-analysis.md)：描述实际复制代码的有限静态观察。
- [IEEE 802.11相关官方资料及来源清单](protocols/ieee80211/README.md)：保留IEEE历史教程和相关RFC原件、版本及更新关系。

上述材料不证明产品构建、驱动运行或标准符合性。
