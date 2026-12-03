# 方舟智药 Ark-IDDP

**以靶标基因为入口的计算药物发现与候选化合物证据评估平台**

方舟智药面向早期药物发现、靶标研究和科研教学场景，将靶标注释、蛋白结构获取、结合口袋分析、实验活性记录、分子对接和结果解释整合为一条可追溯的计算流程。用户输入一个人类基因符号，平台自动完成从靶标识别到候选化合物排序的结构化分析，并输出可复现的 Markdown 与 CSV 报告。

![方舟智药平台首页](docs/images/01-platform-home.png)

## 产品定位

传统计算药物筛选通常需要在 UniProt、RCSB PDB、ChEMBL、PubChem、PyMOL、fpocket、AutoDock Vina 等多个工具之间手工切换。方舟智药将这些分散步骤组织为统一工作流，并记录每一步的数据来源、工具版本、输入结构和计算结果。

平台强调以下原则：

- **数据可追溯**：靶标、结构、活性记录和理化性质均保留来源标识。
- **结果可复现**：输入结构、对接盒、工具参数和输出构象均保存。
- **证据分级**：实验活性、数据库注释、分子对接预测和语言模型解释分别展示。
- **计算协议自验证**：候选化合物筛选前，先使用共晶配体进行重对接和 RMSD 验证。
- **低门槛使用**：通过浏览器完成分析，无需在本地配置完整计算环境。

方舟智药输出的是早期计算筛选证据，不替代细胞实验、动物实验或临床研究。

## 核心能力

### 1. 靶标注释与结构检索

- 根据 Gene Symbol 查询 UniProt 中经过审阅的人类蛋白条目。
- 获取 UniProt accession、蛋白名称、功能描述和疾病关联注释。
- 从 RCSB PDB 检索实验结构，综合分辨率、序列覆盖率、共晶配体和实验方法进行结构适用性评分。
- 缺少适用实验结构时，回退至 AlphaFold DB 预测模型。

### 2. 结合口袋分析

- 优先调用 fpocket 进行结合口袋检测。
- Windows 环境默认使用 P2Rank 完成口袋几何分析。
- 输出口袋评分、中心坐标、预测概率和关键残基。
- 根据首选口袋中心截取受体邻近区域，降低无关结构对对接网格的干扰。

### 3. 共晶配体重对接验证

- 自动提取实验结构中的最大共价配体作为阳性对照。
- 清理多分子片段、未连接原子和不兼容 PDBQT 拓扑。
- 使用与候选化合物相同的受体、对接盒和 Vina 参数执行重对接。
- 计算重对接构象与晶体构象的 RMSD。
- `RMSD ≤ 2.0 Å` 表示计算协议通过；未通过时在界面和报告中明确提示谨慎解释。

![共晶配体重对接验证](docs/images/03-redocking-validation.png)

### 4. 实验活性与候选化合物选择

- 通过 UniProt 中的 ChEMBL 交叉引用直接定位靶标。
- 获取 ChEMBL 的 `IC50`、`Ki`、`Kd`、`EC50` 和 pChEMBL 记录。
- 使用 RDKit Morgan 指纹进行结构去冗余，保留具有骨架多样性的候选化合物。
- 结合分子量、LogP、氢键供体、氢键受体和 TPSA 进行理化性质预筛选。

### 5. 分子对接与复合物展示

- 使用 RDKit 生成候选化合物三维构象。
- 使用 Open Babel 完成受体和配体 PDBQT 制备。
- 使用 AutoDock Vina 执行分子对接，输出最优构象和 Vina 对接评分。
- 将最优配体构象与受体合并为复合物 PDB。
- 使用本地 PDBe Molstar 在浏览器中展示蛋白、口袋和候选配体。

![KRAS 分析结果](docs/images/02-kras-analysis-result.png)

### 6. 证据分层与报告输出

候选化合物信息不再将实验数据与计算推断混合：

- **ChEMBL 实验活性**：展示活性类型、标准值、单位和 pChEMBL。
- **AutoDock Vina 分子对接**：展示预测对接评分和构象生成状态。
- **计算解释**：由 DeepSeek 或本地规则模板生成，不参与实验活性或对接分数计算。

![候选化合物证据](docs/images/04-candidate-evidence.png)

平台支持输出：

- Markdown 分析报告
- 候选化合物 CSV
- 受体-配体复合物 PDB
- 任务日志与数据来源信息

## 数据源

![数据库与数据源](docs/images/05-data-sources.png)

| 数据源 | 用途 | 接入方式 |
| --- | --- | --- |
| UniProt | 靶标注释、基因信息、疾病关联、ChEMBL/PDB 交叉引用 | REST API |
| RCSB PDB | 实验结构、共晶配体、结构元数据 | REST API / PDB 下载 |
| AlphaFold DB | 实验结构缺失时的预测结构 | REST API |
| ChEMBL | 靶标、生物活性记录、pChEMBL、分子标识 | REST API |
| PubChem | CID、分子量、XLogP、HBD、HBA、TPSA、二维结构 | PUG REST API |
| fpocket / P2Rank | 蛋白结合口袋检测 | 本地计算 |
| Open Babel | 结构格式转换、加氢、PDBQT 制备 | 本地计算 |
| AutoDock Vina | 分子对接与预测结合评分 | 本地计算 |
| DeepSeek | 结构化结果的科研摘要与机制假设 | 服务端 API，可选 |

DrugBank、ZINC 和 TCMSP 在产品界面中作为扩展数据源参考，尚未接入实时计算流程。

## 计算流程

```mermaid
flowchart LR
    A[靶标基因] --> B[UniProt 靶标注释]
    B --> C[RCSB PDB / AlphaFold DB]
    C --> D[P2Rank / fpocket 口袋分析]
    C --> E[共晶配体重对接]
    D --> E
    E --> F{RMSD ≤ 2.0 Å}
    B --> G[ChEMBL 实验活性]
    G --> H[RDKit 结构去冗余]
    F --> I[AutoDock Vina]
    H --> I
    I --> J[PubChem 理化性质]
    I --> K[受体-配体复合物]
    J --> L[候选化合物证据表]
    K --> L
    L --> M[Markdown / CSV 报告]
```

平台将靶标识别、结构评估、口袋检测、阳性对照重对接、候选化合物选择、分子对接和证据整理组织为异步任务。任务状态、日志和结果写入 SQLite，可在页面中查看、取消和删除。

## 示例：KRAS

以下结果由平台实际执行得到。

### 输入

```text
靶标基因：KRAS
UniProt：P01116
```

### 结构选择

| 项目 | 结果 |
| --- | --- |
| PDB | 9IAY |
| 分辨率 | 0.95 Å |
| 序列覆盖率 | 约 90% |
| 共晶配体 | WYU |
| 结构适用性评分 | 69.19 |

### 口袋与重对接验证

| 项目 | 结果 |
| --- | --- |
| 口袋检测器 | P2Rank |
| 首选口袋 | pocket1 |
| P2Rank 评分 | 27.27 |
| 预测概率 | 0.919 |
| 对接盒中心 | `(21.8003, 0.6218, 13.3278)` |
| 对照配体 | WYU |
| 对照 Vina 评分 | -12.784 kcal/mol |
| 重对接 RMSD | 0.312 Å |
| 验证结论 | 通过 |

### 候选化合物

| 候选化合物 | ChEMBL ID | 实验活性 | pChEMBL | Vina 对接评分 |
| --- | --- | ---: | ---: | ---: |
| CHEMBL4857438 | CHEMBL4857438 | IC50 0.2 nM | 9.70 | -9.765 kcal/mol |
| CHEMBL6149922 | CHEMBL6149922 | Kd 0.05 nM | 10.30 | -8.651 kcal/mol |
| CHEMBL6146640 | CHEMBL6146640 | Kd 0.16 nM | 9.80 | -7.789 kcal/mol |

KRAS 示例说明：结构适用性和重对接验证均通过，但 Vina 对接评分仍然只是计算预测值，不能直接解释为实验结合亲和力或临床疗效。

## 技术架构

```text
React 19 + TypeScript + Vite
            │
            │ /api
            ▼
        FastAPI
            │
            ├── SQLite 任务持久化
            ├── 单/多 worker 异步队列
            ├── UniProt / RCSB / AlphaFold
            ├── ChEMBL / PubChem
            ├── RDKit / Open Babel
            ├── P2Rank / fpocket
            ├── AutoDock Vina
            └── DeepSeek 可选解释
            │
            ▼
Markdown · CSV · PDB · JSON
```

主要技术：

- **前端**：React 19、TypeScript、Vite、Tailwind CSS、Recharts、PDBe Molstar
- **后端**：FastAPI、Pydantic、SQLite、asyncio 队列
- **计算化学**：RDKit、Open Babel、AutoDock Vina
- **口袋检测**：fpocket / P2Rank
- **外部数据**：UniProt、RCSB PDB、AlphaFold DB、ChEMBL、PubChem
- **语言模型**：DeepSeek OpenAI-compatible API，可选

## 项目结构

```text
.
├── App.tsx                     # 产品主界面
├── services/
│   └── apiService.ts           # 前端任务 API
├── backend/
│   ├── app/
│   │   ├── clients.py          # 外部数据库客户端
│   │   ├── pipeline.py         # 计算流程与报告
│   │   ├── tools.py            # 结构、口袋与对接工具
│   │   ├── manager.py          # 异步任务队列
│   │   └── store.py            # SQLite 任务存储
│   ├── tests/                  # 后端测试
│   ├── install-tools.ps1       # Vina/P2Rank 下载
│   ├── run.ps1                 # 后端启动脚本
│   └── .env.example            # 环境变量模板
├── docs/images/                # README 截图
└── public/vendor/molstar/      # 本地三维结构查看器
```

## 本地运行

### 环境要求

- Node.js 20 或更高版本
- Python 3.12
- Open Babel 3.1
- Java 17–21，用于 P2Rank
- Windows PowerShell

Linux 环境可安装原生 fpocket 并配置 `FPOCKET_BIN`，系统会优先使用 fpocket。

### 安装

```powershell
npm install
.\backend\install-tools.ps1
```

首次运行后端时，`backend\run.ps1` 会创建 Python 虚拟环境并安装依赖。

### 配置 DeepSeek

复制环境变量模板：

```powershell
Copy-Item backend\.env.example backend\.env
```

填写：

```dotenv
DEEPSEEK_API_KEY=your_deepseek_api_key
```

密钥仅由 FastAPI 后端读取，不会发送到浏览器。未配置密钥时，平台仍执行全部真实数据查询、结构分析、重对接和 Vina 计算，并使用本地规则生成摘要。

### 启动

```powershell
.\start-dev.ps1
```

访问地址：

- 前端：<http://127.0.0.1:3000>
- 后端接口文档：<http://127.0.0.1:8000/docs>

## API

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/api/health` | 后端状态与计算工具检查 |
| `POST` | `/api/pipeline` | 创建靶标分析任务 |
| `GET` | `/api/jobs` | 获取任务列表 |
| `GET` | `/api/jobs/{job_id}` | 查询任务状态与结果 |
| `POST` | `/api/jobs/{job_id}/cancel` | 取消任务 |
| `DELETE` | `/api/jobs/{job_id}` | 删除任务记录 |
| `GET` | `/api/jobs/{job_id}/report` | 下载 Markdown 报告 |
| `GET` | `/api/jobs/{job_id}/results.csv` | 下载候选化合物 CSV |
| `GET` | `/api/jobs/{job_id}/complex.pdb` | 下载受体-配体复合物 |

## 测试

```powershell
npx tsc --noEmit
npm run build
.\backend\.venv\Scripts\python.exe -m pytest backend\tests -q
```

测试覆盖任务存储、ChEMBL 查询回退、配体片段清理、PDBQT 有效性、RMSD 计算和 API 参数校验。

README 截图可通过开发服务器自动更新：

```powershell
npm run docs:screenshots
```

## 移动端

产品支持桌面和移动端布局，提供移动导航、可滚动数据源说明、响应式候选表和历史任务查看。

<img src="docs/images/06-mobile-home.png" alt="移动端首页" width="390">

## 适用性与限制

方舟智药适用于：

- 靶标和候选化合物的早期计算筛选
- 公共数据库证据整理
- 分子对接教学与科研训练
- 候选化合物计算流程演示
- 后续湿实验研究的假设生成

需要明确的限制：

- Vina 对接评分不是实验测定的结合自由能。
- 共晶配体 RMSD 通过只说明当前对接参数具有一定重现性，不代表所有候选化合物结果均可靠。
- ChEMBL 活性记录需要结合实验体系、细胞类型、靶标构建和测定方法解释。
- 平台不执行临床疗效预测或直接给出用药建议。
- 正式生产部署需要增加身份认证、访问控制、任务配额和审计日志。

## 科研与教学用途

方舟智药用于科研探索与教学演示。所有计算结论均应结合原始文献、数据库记录和后续实验验证使用。
