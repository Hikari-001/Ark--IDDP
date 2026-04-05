<div align="center">
  <img alt="Ark-IDDP Banner" src="https://via.placeholder.com/1200x400/0B1021/00F0FF?text=Ark+Intelligent+Drug+Discovery+Platform" width="100%" />

  # 🧬 方舟智药 (Ark-IDDP)

  **基于多组学图谱与大模型的 AI 药物发现一体化开源平台**
  
  *Decipher the Microenvironment, Design the Future.*

  <p align="center">
    <a href="https://react.dev/"><img src="https://img.shields.io/badge/React-19.2-61DAFB?logo=react&logoColor=white" alt="React"></a>
    <a href="https://www.typescriptlang.org/"><img src="https://img.shields.io/badge/TypeScript-5.8-3178C6?logo=typescript&logoColor=white" alt="TypeScript"></a>
    <a href="https://vitejs.dev/"><img src="https://img.shields.io/badge/Vite-6.2-646CFF?logo=vite&logoColor=white" alt="Vite"></a>
    <a href="https://ai.google.dev/"><img src="https://img.shields.io/badge/Google_Gemini-Pro_1.5-FFB300?logo=google&logoColor=white" alt="Gemini AI"></a>
    <a href="https://github.com/yourusername/ark-iddp/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License"></a>
  </p>
</div>

---

##  项目简介 (Introduction)

**方舟智药 (Ark Intelligent Drug Discovery Platform)** 是一个集成化、自动化、智能化的生物医药 SaaS 平台。本项目以**“基因符号 (Gene Symbol)”**为唯一入口，融合了 Google Gemini 大模型的语义推理能力与 UniProt、ChEMBL、RCSB PDB 等权威生物数据库，实现了从靶点验证、结构预测、结合口袋分析到大规模虚拟筛选、药化属性评估的**全链路闭环**。

本项目不仅仅是一个软件工具，其底层逻辑由团队发表于 **《Science Advances》 (IF: 13.6)** 的泛癌种成纤维细胞图谱及**两项国家发明专利**（合成致死算法 & REO 临床决策算法）提供硬核学术支撑。

## 核心特性 (Key Features)

-  **混合智能数据编排 (Hybrid Data Orchestration):** 采用“真实 API 数据优先，大模型 AI 辅助推理”的策略，彻底消除 AI 在生物学数据上的“幻觉”。
-  **一键式智能分析管线 (One-Click Pipeline):** 输入目标基因（如 `EGFR`, `TSPAN8`），系统自动执行 6 大核心步骤，输出具备临床转化潜力的候选先导化合物 (PCC)。
-  **内置合成致死药效预测 (Synthetic Lethality):** 突破传统分子对接仅看“物理结合”的局限，结合专利算法预测药物在特定基因网络下的“生物学致死效应”。
-  **出版级数据可视化 (Publication-Ready Viz):** 
  - 集成 WebGL 实现 3D 蛋白质结构与结合口袋（Binding Pockets）的实时交互渲染。
  - 集成 Recharts 自动绘制候选分子 ADMET 理化属性雷达图。
-  **极客风格终端交互 (Terminal UI):** 创新性地集成实时系统日志终端（System Log Terminal），让黑盒的药物筛选过程变得完全透明可释（Explainable AI）。

##  学术与专利背书 (Scientific Foundation)

本平台的核心算法与靶点库受以下科研成果保护与支撑：
*   **高分辨率靶点图谱：** 基于团队发表的 *Science Advances* 论文，独家定义了 **TSPAN8+ 染色质重塑成纤维细胞**等肿瘤微环境关键靶点。
*   **核心算法专利 1：** 《一种基于遗传互作特征的抗肿瘤药物药效预测方法及系统》（CN118299060A）。
*   **核心算法专利 2：** 《一种中晚期结直肠癌治疗方案决策算法》（CN114300089A）。

##  快速开始 (Getting Started)

### 前置要求 (Prerequisites)
- [Node.js](https://nodejs.org/) (v18.0.0 或更高版本)
- NPM, Yarn 或 pnpm


