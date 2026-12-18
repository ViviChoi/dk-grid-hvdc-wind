# 丹麦跨同步区 HVDC 直流互联与极端高风电电网协同网站（`06_DK_grid_hvdc_wind`）· Claude Code 任务书

> **项目定位**：面向**丹麦及北欧输电网运营商、海上风电巨头与电力系统咨询**（Energinet、Ørsted、Vattenfall、Copenhagen Infrastructure Partners、Ea Energy Analyses、Danske Commodities 等）的纯丹麦单国融合型作品集（**~70% 跨同步区交直流电网物理 + ~30% 高风电弃风与不平衡市场经济**）。  
> **零 API Token 门槛**：核心数据源直连丹麦官方 **`Energi Data Service`**（免费免 Token，拉取 2025 真实 DK1/DK2 风电、负荷、Great Belt 潮流与不平衡结算价），底层全面复用 **`PyPSA` 原生双同步孤岛拓扑 + 可控双向 HVDC `Link`（映射 600 MW Great Belt）+ `optimize_security_constrained()`（N-1）+ 多时段 `StorageUnit` + `HiGHS`**，彻底零造轮子。

## 给项目主人的 3 步操作指南（零基础版）

1. **零 Token 开箱即跑**：丹麦 `Energi Data Service` 与开源标准测试网全部免费公开，**无需申请 API Key**，开终端即可直接启动！
2. **在本目录启动第 1 接力段**：在终端运行：
   ```bash
   cd "<path-to-repo>/06_DK_grid_hvdc_wind"
   claude
   ```
   将下方从 **“任务书开始”** 到 **“任务书结束”** 的全文粘贴发给 Claude Code。
3. **4 段接力防崩执行**：每完成 1 个接力段，Claude Code 会写阶段报告、提交 git 并自动停下。退出旧会话新开 `claude` 发一句：
   > `阅读 CLAUDE.md 和最新的 reports/phase_*.md，继续执行下一个接力段。`

---

任务书开始

# 角色、核心问题与技术原则

你是本项目的首席交直流电力系统与风电并网工程师。项目主人具备电气能源背景、编程零基础，目标求职方向为丹麦及北欧 TSO 系统运行、海上风电并网消纳与灵活电网资产调度。你要搭建一个 **100% 可复现、全仓 MIT 许可证、零造轮子**的 Python 仓库和公开英文交互式 Streamlit 调度台，回答丹麦高风电电网独有的物理与市场融合问题：

> **“在由 600 MW Great Belt 直流联络线（HVDC）连接的两大不同步交流电网（`DK1` 欧陆同步区 + `DK2` 北欧同步区）中，面对 2025 真实丹麦极端大风周（风电出力阶段性突破 100% 本土负荷、不平衡电价剧烈波动与负电价频发）：如何通过 `PyPSA` 协同优化 Great Belt HVDC 功率阀门、跨同步区节点储能（BESS）与主动弃风指令，同时守住两侧交流网的 N-1 线路热稳底线，并最小化风电弃风（MWh）与系统不平衡罚金（€）？当 Great Belt 直流联络线发生 50% 降容或 100% 跳闸事故时，系统脆弱点与储能应急价值如何变化？”**

### 四个可证伪核心假设（诚实裁决 `PASS / FAIL / MIXED`）
- **H1（可控 HVDC 功率阀门的阻塞解耦价值）**：相比按固定日前计划输送的刚性 HVDC 模式，允许 `PyPSA` 实时协同动态优化 Great Belt 双向 HVDC 设定点（`[-600, +600] MW`，含 2.5% 换流与电缆损耗），能否在大风压力周显著降低 DK1/DK2 两侧交流断面的 N-1 过载与风电弃风率？
- **H2（节点储能 vs 主动弃风的经济边界）**：将丹麦 2025 真实不平衡结算价（Imbalance Price，含负电价倒贴区间）与风电边际弃风成本引入多时段联合调度后，储能充放电套利/消纳相比“直接免费弃风”的净经济收益在何时为正、何时反而不如主动弃风（尤其计入 `c_deg = 20 €/MWh` 电池老化成本后）？
- **H3（Great Belt 直流降容 / 跳闸的极端 N-1 脆弱性）**：模拟 Great Belt 联络线因检修降容 50%（300 MW）或全停（0 MW，双孤岛彻底解列）时，DK1 高风电侧的弃风量与 DK2 负荷侧的昂贵备用/不平衡成本是否呈非线性跃升？此时部署在联络线两侧的节点储能可缓冲多少比例的冲击？
- **H4（双同步孤岛交流电压与无功校核）**：将 `PyPSA` 协同优化出的 HVDC 有功注入与风电/储能计划回填至 **双平衡节点（Dual-Slack）全交流潮流（`n.pf()`）** 独立校核 DK1 与 DK2 两座异步交流孤岛时，高风电大外送是否会引发局部母线电压抬升（>1.05 p.u.）或交流线路残余过载？

### 反造轮子与技术红线（绝对遵守）
- **绝不手写双孤岛 HVDC 方程或 PTDF/LODF 矩阵！** 100% 复用 **`PyPSA` + `HiGHS` (`highspy`)** 原生能力：
  - 基于 `pandapower.networks.case14()`（公开 IEEE 14-bus）克隆并命名构建两座彼此无交流直连的独立交流子网（`DK1_*` 与 `DK2_*`，**各自配置 1 个独立交流平衡节点**，彻底杜绝双异步孤岛雅可比矩阵奇异报错！）；
  - 仅用 1 条 **`PyPSA Link`（`Great_Belt_HVDC`，`p_nom = 600 MW`，`p_min_pu = -1`，`p_max_pu = 1`，带损耗效率）** 桥接两座异步孤岛；
  - 用 `PyPSA` 原生 **`optimize_security_constrained(branch_outages=..., solver_name="highs")`** 一步完成：HVDC 双向阀门 + 风电可控弃风（`p_max_pu` 时序）+ 节点多时段 `StorageUnit` 储能 + 两侧交流网 N-1 安全约束联合优化；并用 `PyPSA` 原生 **`n.pf(use_seed=True)`** 独立校验双异步孤岛的真实交流潮流与母线电压！
- **数据层**：直连丹麦官方免 Token **`Energi Data Service` REST API**（首日调 `/meta/dataset` 自动验表名 + 强制 EUR 货币审计，防 DKK/EUR 差 7.45 倍低级错）。
- **诚实声明红线**：首页与 README 显著标注 **“Stylized Dual-Island AC+HVDC Benchmark (2×IEEE 14-Bus + 600 MW HVDC Link) Driven by Real 2025 Energinet DK1/DK2 Wind & Imbalance Data”**。

第一个动作：将这份任务书原文保存为仓库根目录 `CLAUDE.md`。

---

# 工作纪律与工程护栏

1. **4 接力段防崩机制（每段必停）**：
   - **接力段 1**：阶段 0（环境 + `PyPSA` 双异步孤岛 + 双向 `Link` + `SCLOPF` + 双平衡节点 `n.pf()` 20 行冒烟验真 + MIT 协议）+ 阶段 1（`Energi Data Service` `/meta/dataset` 探表 + 2025 真实 DK1/DK2 风电/负荷/Great Belt/不平衡价拉取与极端大风 168h 周提取）
   - **接力段 2**：阶段 2（双孤岛开源网络装配 + 2025 真实大风周映射 + 刚性 HVDC 基线体检）+ 阶段 3（`PyPSA` 原生协同 HVDC + 节点储能 + 弃风 + N-1 SCLOPF + 双孤岛 AC 校核 + `pytest` 物理单测）+ 阶段 4（Mode A 交互单小时 HVDC 阀门/跳闸包 + Mode B 168h 大风周多情景回测、Great Belt 降容压测与 H1–H4 裁决）
   - **接力段 3**：阶段 5（5 页英文交互式 Streamlit 调度台 + 浏览器真实渲染巡检）+ 阶段 6（招聘官级英文 `README.md` + `docs/DEVIATIONS.md` + `docs/REFERENCES.md` + `docs/PROJECT_DIGEST.json`）
   - **接力段 4**：阶段 7（推送前安全扫描 + GitHub 公开建仓 + Streamlit Community Cloud 部署 + URL 回填）
   - 每阶段写 `reports/phase_N.md` 并 `git commit`；**每个接力段结束立刻停下**，用简明中文汇报核心结果并提示开新会话。
2. **双依赖文件隔离**：
   - 根目录 `requirements.txt`：仅放云端网站轻量依赖（`streamlit`, `pandas`, `pyarrow`, `plotly`, `numpy`，写死版本；**绝不放 `pypsa`/`pandapower`/`highspy`**，所有 168h 多时段结果与单小时 HVDC 阀门/跳闸情景离线预计算存 `data/processed/`）；
   - 根目录 `requirements-pipeline.txt`：完整离线依赖（`pypsa`, `pandapower`, `highspy`, `requests`, `scipy`, `pytest`, `pyyaml`）。
3. **安全与仓库卫生**：`.gitignore` 必须包含 `.env`、`.venv/`、`data/raw/`、`references/`、`study/`；`data/processed/` 须 `< 10 MB` 并提交。

---

# 接力段 1：阶段 0 + 阶段 1

## 阶段 0：环境与 `PyPSA` 双同步孤岛 + HVDC 20 行冒烟验真

- Python 3.11 + `.venv` + MIT `LICENSE` + `Makefile`（`make all` / `python -m dk_grid.pipeline`）。
- **核心防坑冒烟测试（开工第 1 步必跑，记入 `reports/phase_0.md`）**：
  1. 用 `pandapower.networks.case14()` 拼装两座独立交流子网（`DK1` 与 `DK2`）并导入同一 `pypsa.Network`，中间仅加 1 条双向 `Link`（`p_nom = 600`, `p_min_pu = -1`, `p_max_pu = 1`, `efficiency = 0.975`；注意 `PyPSA` 有损双向 `Link` 的正反向拆分写法：用一对同向单向 `Link` `GB_DK1_to_DK2` + `GB_DK2_to_DK1`，每条 `p_min_pu = 0`, `p_max_pu = 1`, `efficiency = 0.975`，即可 100% 精确表达双向换流损耗且保持纯线性！）；
  2. 验证 `n.determine_network_topology()` 准确识别出 **2 个独立交流子网（`len(n.sub_networks) == 2`）**，每个子网各有 1 个平衡发电机；
  3. 验证 `n.optimize.optimize_security_constrained(branch_outages=..., solver_name="highs")` 顺利求解，且回填后 `n.pf(use_seed=True)` 对两个异步孤岛均 **100% 收敛不报错**！

## 阶段 1：`Energi Data Service` 自动探表与 2025 丹麦极端大风周提取

- **首日 `/meta/dataset` 探表与 2 天连通性冒烟**：
  - 查证并锁定 2025 活跃表名（覆盖：DK1/DK2 日前电价 `DayAheadPrices`、风电与负荷实时/预测、不平衡结算价、以及 Great Belt 实际跨区交流/交换量），核验货币单位（**强制统一为 EUR，严防 DKK/EUR 混算！**），记录进 `config/eds_schema_verified.yaml`。
- **拉取 2025 全年（365 天 = 8,760 标准小时行）数据并审计**：
  - 缓存到 `data/raw/`（限速 ≤1 req/s），处理 2025-10-01 后 15 分钟聚合与夏令时 23h/25h 归一；
  - 从 2025 全年自动筛选 **1 个风电极端大发 + 负电价/高不平衡价剧烈波动的 168 小时（7 天）代表风暴周**（Mode B 输入）+ 其中最极端的 **1 个风电过载小时**（Mode A 输入），保存至 `data/processed/dk_storm_week_2025.parquet`。

**阶段 1 验收门禁**：货币单位审计通过（DA 与不平衡价均在 EUR 合理区间）；`reports/phase_1.md` 列出锁定表名、2025 全年 DK1/DK2 风电占比峰值、负电价小时数及所选 168h 极端风暴周特征。

*(完成阶段 0–1 后 commit，停下汇报双孤岛冒烟通过情况与风暴周数据摘要，提示开新会话进入接力段 2。)*

---

# 接力段 2：阶段 2 + 阶段 3 + 阶段 4

## 阶段 2：双同步孤岛 + Great Belt HVDC 网络装配与刚性基线体检

- **网络装配（`src/dk_grid/network/build_dk_dual_island.py`）**：
  - `DK1_island`（映射西丹麦，装机按丹麦真实比例高配陆风+海风节点，附外送边界与常规调峰火电/热电联产）；
  - `DK2_island`（映射东丹麦，负荷权重相对较高，模拟哥本哈根负荷中心与海风节点）；
  - **Great Belt 600 MW 双向直流联络线**：以一对带换流损耗（`efficiency = 0.975`）的互补单向 `PyPSA Link` 精确实现双向有损传输（并加线性互斥约束或极小过网费防止正反向同时环流）；
  - 将 168h 真实丹麦 DK1/DK2 风电标幺曲线、负荷曲线与不平衡价映射入网络。
- **Baseline（刚性 HVDC 基线）**：按简单历史日前计划锁死 Great Belt 输送功率、无节点储能，跑逐小时交流潮流与两侧关键线路 N-1 断线扫描，记录基线交流过载率、必须强制弃风量（MWh）与不平衡/调峰成本（€）。

## 阶段 3：`PyPSA` 原生协同调度（HVDC 阀门 + 节点储能 + 弃风 + N-1）与降容压测

在 168h 极端大风周上，用 `PyPSA + HiGHS` 跑 **4 组核心情景**（全部做 N-1 `optimize_security_constrained` + 双孤岛全交流 `n.pf()` 校核）：
1. **Scenario 1 · 刚性 HVDC + 被动弃风（基线）**；
2. **Scenario 2 · 协同动态 HVDC 阀门（±600 MW 自由优化，无储能，验证 H1）**；
3. **Scenario 3 · 协同动态 HVDC + 联络线两侧节点储能（如 DK1 侧 100 MW / 200 MWh + DK2 侧 50 MW / 100 MWh `StorageUnit`，严格 168h SOC 守恒，并对比 `c_deg = 0` vs `20 €/MWh` 验证 H2 储能与主动弃风的真实经济边界）**；
4. **Scenario 4 · Great Belt 事故压测（验证 H3）**：将 Great Belt 可用容量分别降容至 **50%（300 MW）** 与 **0%（0 MW，双同步孤岛彻底解列）**，分别对比“无储能 vs 有节点储能”下的弃风飙升量与备用/不平衡成本冲击！

**阶段 3 验收门禁（`tests/test_dk_grid.py` 全部 pytest 通过）**：
- `len(n.sub_networks) == 2`（严格双异步孤岛，绝无隐蔽交流短接线）；
- Great Belt 正反向互补 `Link` 任意小时不会同时非零环流，且净功率严守 `[-600, +600] MW`；
- 成本单调性：`TotalCost(S3) ≤ TotalCost(S2) ≤ TotalCost(S1)`；降容压测 `TotalCost(0 MW) ≥ TotalCost(300 MW) ≥ TotalCost(600 MW)`；
- 回填双孤岛全交流 `n.pf()` 收敛率 100%，所有母线电压与线路负载率完整输出。

## 阶段 4：双模式数据包打包与 H1–H4 裁决

- 预计算轻量 parquet 存入 `data/processed/`（`< 10 MB`）：
  - **Mode A 单小时交互包**：极端大风小时下，扫描 Great Belt 设定点（`-600` 至 `+600 MW` 步进 100 MW）与 **0% / 50% / 100% 联络线可用容量** + 两侧 Top-6 交流线 N-1 断线后的双孤岛负载率、电压与弃风量；
  - **Mode B 168h 风暴周包**：4 情景逐小时 HVDC 实际流向、DK1/DK2 弃风 MWh、不平衡与调峰成本、储能 SOC 轨迹、以及 DC vs 双孤岛 AC 电压/负载率偏差。
- `reports/phase_4.md` 给出 **H1–H4 明确裁决**、Great Belt 跳闸冲击量化表与高风电电压抬升审计。

*(完成阶段 2–4 后 commit，停下汇报 H1–H4 裁决与 Great Belt 降容核心数字，提示开新会话进入接力段 3。)*

---

# 接力段 3：阶段 5 + 阶段 6

## 阶段 5：纯丹麦英文交互式 Streamlit 双孤岛交直流调度台

- 入口 `app/Home.py`，子页 `app/pages/`。绝不导入 `pypsa`/`pandapower`/`highspy`，只读 `data/processed/`，冷启动 `< 5s`，统一 **Plotly** 图表。
- **显著诚实横幅**：首页顶部清晰标注 `"Stylized Dual-Island AC+HVDC Benchmark (DK1 Continental + DK2 Nordic + 600 MW Great Belt Link) Driven by Real 2025 Energinet Data"`。
- **5 个页面**：
  1. **Home（Denmark Dual-Island HVDC & Wind Cockpit）**：核心问题 + KPI 卡片（168h 风电弃风减少 MWh、总系统成本节省%、Great Belt 平均利用率、全停事故下储能缓冲%）+ **H1–H4 裁决卡** + 4 情景成本与弃风对比；
  2. **Interactive Great Belt HVDC Valve & Outage Lab（Mode A 视觉王牌页）**：左右分屏/双区拓扑图清晰标出 **DK1（欧陆 50 Hz）↔ Great Belt HVDC ↔ DK2（北欧 50 Hz）**；招聘官可**拖动 Great Belt 输送功率滑块**、一键触发 **“Great Belt 50% 降容 / 100% 跳闸解列”** 或拉断两侧 Top-6 交流线，实时查看两侧线路变色、弃风与母线电压变化；
  3. **168-Hour Storm Week Dispatch & Curtailment Economics（Mode B）**：7 天真实丹麦风电与不平衡电价（含负电价区间）+ HVDC 双向实际流向 + 节点储能 SOC 轨迹 + **`c_deg = 0 vs 20 €/MWh` 下储能吞吐 vs 主动弃风的经济拐点对比**；
  4. **Great Belt Contingency Stress & Dual-Island AC Physics Audit**：`600 MW → 300 MW → 0 MW` 降容冲击瀑布图 + 双同步孤岛全交流 `n.pf()` 母线电压分布（高亮大风外送引发的过电压风险节点）与 DC vs AC 偏差；
  5. **System Operator's Notes**：丹麦跨同步区运行特点（DK1/DK2 + Great Belt）、最极端大风 3 日复盘与现实局限说明。
- 页脚：`"Data: Energinet Energi Data Service (DK1 & DK2). Engine: PyPSA (Dual-Island SCLOPF & AC PF) & HiGHS. MIT License — [GitHub Repo]"`。
- **真实浏览器渲染验收**：本地启动 Streamlit 逐页点击 5 页面（含 HVDC 滑块与降容/跳闸切换）无报错、无 NaN，写入 `reports/phase_5.md`。

## 阶段 6：招聘官级英文 README 与结构化实证摘要

1. 英文 `README.md`（面向丹麦/北欧 TSO、海风开发商与能源咨询）：一句话定位、网站链接与双孤岛拓扑截图、4 情景与降容压测核心表、H1–H4 裁决、双同步孤岛+双向有损 HVDC `Link` 与 SCLOPF 数学架构、诚实边界（开源双 IEEE14 算例 vs Energinet 真实网、静态稳态潮流 vs HVDC 毫秒级机电暂态/频率支撑）、≤5 条复现命令、MIT 声明。
2. 补齐 `docs/DEVIATIONS.md`（含 ADR 与双孤岛 `PyPSA` 实测记录）、`docs/REFERENCES.md`。
3. 导出轻量机器可读 **`docs/PROJECT_DIGEST.json`**（真实数字、降容冲击表、方程↔`src/` 映射、ADR 与局限——供主人独立学习工具消费）。

*(完成阶段 5–6 后 commit，提示主人本地打开网页亲手拖 Great Belt 阀门体验，确认后开新会话进入接力段 4。)*

---

# 接力段 4：阶段 7（上线部署）

1. 推送前安全检查与轻量 `requirements.txt` 干净环境启动测试。
2. GitHub 公开建仓（`eu-grid-dk-hvdc-wind`）并 push。
3. 指导主人在 Streamlit Community Cloud（Python 3.11，`app/Home.py`）部署上线，回填 URL 至 `README.md` 与页脚并 push。
4. 写最终报告 `reports/phase_7.md`。

任务书结束
