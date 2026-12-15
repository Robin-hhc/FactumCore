# 工具文档维护

按[文档目录](README.md)维护各主题。安装与排障统一写入 DEPLOY，发行命令写入 NPM-PUBLISH，客户端上报写入 USAGE-COLLECTION。改动命令时核对运行代码、相应 Skill 和宿主调用。

安装目录仅复制 DEPLOY 和运行文件等必要内容。保持 DEPLOY 独立可读，其他随包页面只链接同包交付的文件。

在源码包中维护[面板 CLI 契约](面板CLI契约.md)，按[场景清单](../evals/SCENARIOS.md)选择范围并[运行验证](../evals/README.md)。
