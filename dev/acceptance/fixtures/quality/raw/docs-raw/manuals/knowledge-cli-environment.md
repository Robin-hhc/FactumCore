# Knowledge CLI 基础环境安装与自检

适用对象是运行 knowledge 命令的宿主账户与执行机器。这份说明不定义设备固件的数据帧发送、缓冲区借用或内存释放行为。

## 基础环境

执行机器需要 Node.js 18 或更新版本，以及带 pip 的 Python 3.10–3.12。被选择的 Python 应有可用 pip，安装目标允许当前执行账户写入。Knowledge CLI 通过 npm 的全局安装注册 knowledge 命令；实际 npm registry 地址由部署环境提供，安装该包时需允许 @himate/knowledge-cli 的安装脚本。

安装后先运行 `knowledge --version` 核对实际入口，再运行 `knowledge setup`。setup 使用选定 Python 安装并复查基础锁定依赖。基础能力支持知识库绑定、原件浏览和上传、查询、索引以及 Markdown/TXT 入库。

## 依赖就绪检查

`knowledge doctor --environment-only --json` 检查执行端基础环境，尚未选择知识根时也可以使用。已明确知识库时，运行 `knowledge doctor --knowledge-root "<知识根绝对路径>" --json`，核对同一根的配置与环境。

有效环境报告中，ready 表示所查范围就绪，needs_install 表示依赖缺失或版本不符，needs_cli 表示命令待注册或修复。应读取本次报告结果，不以进程能启动代替全部能力就绪。

本说明只覆盖基础环境。PDF、Office、OCR等能力按对应需求另外准备，不能根据基础范围的ready推断全部文档转换能力已就绪。

## 执行账户与命令发现

运行端的 PATH 应能发现 knowledge。改变解释器设置或安装 PATH 后，应使用相同账户重新检查；Windows 安装后可用新终端核对，PowerShell 脚本受限时可使用 npm.cmd。选择解释器可用 HIMATE_KNOWLEDGE_PYTHON，OpenFlow 也可用 OPENFLOW_KNOWLEDGE_PYTHON；宿主设置变更后需要重启对应宿主。

本流程的结果是宿主知识工具是否就绪，不表示任何设备接口已被调用、缓冲区已归还或无线数据已发送成功。
