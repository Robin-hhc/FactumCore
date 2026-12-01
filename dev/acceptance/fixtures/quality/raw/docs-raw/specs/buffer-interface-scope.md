# Profile 2 发送缓冲区接口核对

版本2.0，适用运行参数profile=2。本文范围是设备发送接口的内存所有权合同，帮助调用方判断借出期间能否修改缓冲区，以及何时重新获得修改和释放权限。

调用方最初持有OWNER_CALLER缓冲区。`tx_buffer_claim_v2()`只接受非空且owner为OWNER_CALLER的对象，成功转为OWNER_TRANSPORT。空指针或重复claim失败，不得重复借出同一个对象。

借出期间调用方不得修改或释放缓冲区。`tx_buffer_complete_v2()`只有在final_completion=true时才归还为OWNER_CALLER。false和中间重试不归还；归还不等于释放内存，重新取得所有权的调用方才负责实际释放。

源码`tx_runtime.c`中的claim、complete、tx_owner和tx_buffer可核对接口状态与返回值，调用方是否遵守合同以及实际硬件效果需要另外证据。

这两个设备接口没有Knowledge CLI、Node.js、Python、pip、setup或doctor入参，也不调用这些宿主工具。knowledge环境是否安装、doctor是否ready，不是claim或complete的准入条件；profile=2也不表示宿主Python版本。设备缓冲区合同的发布不改变《Knowledge CLI基础环境安装与自检》规定的宿主部署步骤。两份说明服务不同执行对象、不同操作目标，不能将宿主安装结果理解为设备内存所有权证明。
