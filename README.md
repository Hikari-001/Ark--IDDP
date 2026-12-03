# 方舟智药 v3

以基因符号为入口的计算药物筛选原型。前端使用 React + Vite，后端使用
FastAPI，实际调用 UniProt、RCSB PDB、ChEMBL、PubChem、P2Rank/fpocket 与
AutoDock Vina，并可选使用 DeepSeek 生成计算证据摘要与机制假设。

当前版本增加了以下可信度与运维能力：

- SQLite 持久化任务、受限并发队列、任务取消和重启恢复
- 结构适用性评分，优先选择高分辨率、高覆盖、含共晶配体的实验结构
- 无实验结构时回退 AlphaFold DB
- 共晶配体重对接、RMSD 程序化验证和协议适用性状态
- RDKit 构象生成与 ChEMBL 候选骨架多样性选择
- 受体口袋邻域截取和 pH 7.4 加氢
- 受体-配体复合物 PDB 与本地 Molstar 三维展示
- 本地 Tailwind 与 Molstar 静态资源，不依赖前端 CDN
- 外部数据库指数退避重试，ChEMBL 优先使用 UniProt 交叉引用的靶点 ID

## 启动

1. 安装前端依赖：`npm install`
2. 下载 Vina/P2Rank：`.\backend\install-tools.ps1`
3. 准备 Python 环境：`backend\run.ps1` 会在首次运行时创建 `.venv`
4. 配置 DeepSeek（可选）：将 `backend\.env.example` 复制为
   `backend\.env`，填写 `DEEPSEEK_API_KEY`
5. 同时启动前后端：`.\start-dev.ps1`

前端地址：<http://127.0.0.1:3000>

后端接口文档：<http://127.0.0.1:8000/docs>

没有 DeepSeek 密钥时，页面和实际计算流程仍可运行，系统使用确定性的本地
摘要模板。DeepSeek 只负责解释已有结果，不生成对接分数。

## 计算流程

`UniProt -> RCSB PDB/AlphaFold -> fpocket/P2Rank -> Open Babel
-> 共晶配体重新对接与 RMSD 验证 -> ChEMBL -> PubChem -> AutoDock Vina
-> 受体-配体复合物 -> Markdown/CSV`

Windows 主机当前使用 P2Rank 进行口袋几何检测；后端优先调用 fpocket，安装或
配置 `FPOCKET_BIN` 后会自动切换到 fpocket。
