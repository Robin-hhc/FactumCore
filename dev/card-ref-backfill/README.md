# 存量知识卡补引用

用于在独立 Linux Git 副本上一次性补齐 `card_ref`。OpenFlow 中的分析者与复核者判断哪些卡应当关联，[脚本](backfill.py)负责分批、校验、预览和写入。[工作流模板](workflow.yaml)与脚本按同一提交取用，均留在开发仓，不随 HiMate 部署。

## 文件放在哪里

| 文件 | 运行时位置 |
|---|---|
| `workflow.yaml` | 隔离 OpenFlow 数据目录下的 `config/workflow-templates/card-ref-backfill/workflow.yaml` |
| `backfill.py` | 独立 Git 副本根目录，与 `himate/` 同级 |

**会话工作目录始终选副本根目录**。模板在该目录执行 `python3 backfill.py`，并在这里写入 `.card-ref-review/`。知识根另行指定，例如副本中的 `himate/himate-knowledge-wifi-mp/`。脚本和审核记录都要放在知识根外。

## 在 OpenFlow 运行

1. 按[开发指南](../../docs/README.md#回收与证据)登记工作目录。准备一份有已发布卡片、来源登记和对应原件的干净 Git 副本，按需带上源码。确认副本没有其他写入者，禁止指向在线库。Linux 执行端需要 Python 3.10+、PyYAML，以及支持 `card_ref` 的 `knowledge` 命令。
2. 启动隔离宿主前，在开发仓根执行下列命令。先将 `COPY` 设为独立副本根的绝对路径，`OPENFLOW_HOME` 设为本轮隔离宿主的数据目录。请使用新的副本和模板目录。

   ```sh
   (
     set -eu
     : "${COPY:?请指定独立 Git 副本根目录}" "${OPENFLOW_HOME:?请指定隔离宿主数据目录}"
     test "$(git -C "$COPY" rev-parse --show-toplevel)" = "$(realpath "$COPY")"
     test "$(realpath "$COPY")" != "$(git rev-parse --show-toplevel)"
     test -z "$(git -C "$COPY" status --porcelain)"
     test -d "$COPY/himate/himate-knowledge-wifi-mp/knowledge"
     test ! -e "$COPY/backfill.py"
     test ! -e "$COPY/.card-ref-review"
     template="$OPENFLOW_HOME/config/workflow-templates/card-ref-backfill"
     test ! -e "$template"
     mkdir -p "$template"
     cp dev/card-ref-backfill/workflow.yaml "$template/workflow.yaml"
     cp dev/card-ref-backfill/backfill.py "$COPY/backfill.py"
     cd "$COPY"
     python3 backfill.py --help
     knowledge --version
   )
   ```

3. 启动 OpenFlow，在副本根新建会话，选择 `coder` 和 `reviewer`，绑定「存量卡关联治理（开发用）」。将下面的路径替换为实际绝对路径后发送。

   > 请在独立 Git 副本 /path/to/copy 执行绑定的工作流。知识根为 /path/to/copy/himate/himate-knowledge-wifi-mp，脚本为 /path/to/copy/backfill.py。每批 5 张，逐卡排查，独立复核后只写入副本。保留并报告旧引用冲突和失效结论，不提交、不推送。

## 检查结果

- 逐卡核对 `git diff -- himate/himate-knowledge-wifi-mp/knowledge`。版本增补指向基础规则，直接使用输入的卡指向解释其来源的卡。仅有同名、执行先后、共用输入或间接传递时不补链。交接依据只留在审核记录中，卡片的 `card_ref` 只写目标 ID。
- 查看 `.card-ref-review/global.json` 中的跳过理由和待治理项，对照 `preview.json` 复查正文追加。仅当本卡已有原件支持时才能补一句说明。检查 `result.json` 中的 lint 和重建索引结果，抽查正向引用与反向链接。
- 写入前暂停可在原副本根运行 `python3 backfill.py next` 查看进度。若写入中断或输入已变化，保留现场排查，从干净副本重新开始，勿沿用旧审批。
- 只移交人工确认过的卡片差异。副本根的脚本、`proposal.json`、`exceptions.json` 和 `.card-ref-review/` 均不纳入知识库提交。
