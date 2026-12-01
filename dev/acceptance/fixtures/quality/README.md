# 入库质量固定素材

这是开发测试素材，不部署到业务知识库。所有业务原件、C样本和人工legacy改写均由本项目为测试合成，无外部商业原件。DOCX/PDF/XLSX为已核对页数、内容与表格的固定输入；canonical正文同时保留。

seeds中的7/11卡是历史真实Terra输出；重复、混约束、跨域seed是在该输出上构造的人工输入。它们都不是本轮模型输出或本轮P5成功凭据。历史观察见historical-baseline.json，原始强约束摘要见historical-oracle.md。

manifest.json列出每份素材的SHA256、字节及逻辑出处；不记录机器绝对目录。准备器只复制小内容，在新workspace重建Git并将历史source_commit绑定到存在且含原件的素材commit，不复制旧Git/SQLite/缓存/receipt/模型/HOME。判据和元信息由准备器返回外部报告，绝不写进模型可见workspace。
