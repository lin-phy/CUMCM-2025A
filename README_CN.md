# CUMCM-2025A

**多平台有限目标时空联合遮蔽的覆盖阶分解与分层优化**

v1.0.0 · **论文审稿中** · [English](README.md) · [复现说明](docs/REPRODUCIBILITY.md) · [现场演示指南](docs/LIVE_DEMO_GUIDE.md) · [GPL-3.0-only](LICENSE)

---

总遮蔽时长增加了多少，其中又有多少真正来自多云团协同？本仓库为 **2025 年全国大学生数学建模竞赛 A 题** 赛后研究论文的完整开源参考实现与复现包。

求解器在任意时刻 $`t`$ 精确判定完全遮蔽有限圆柱目标表面所需的**最少烟幕云团数（最小覆盖阶）** $`r_m(t; x)`$ ，将总有效遮蔽时长分解为互斥的各阶时长 $`T_1, T_2, \dots`$ 。在此基础上，结合单球精确解析核与平台级离线预计算，构建了“离线预计算—在线解耦组装—全物理精化”的分层优化框架，并公开全部 40 维部署参数与回归验算脚本。

## 核心数值结果

Fine 档全物理覆盖阶分解结果（网格 S2， $`\Delta t = 0.001\ \mathrm{s}`$ ，端点容差 $`10^{-4}\ \mathrm{s}`$ ，两相位；三枚来袭目标总飞行时长 $`T_{\mathrm{flight}} = 191.116025\ \mathrm{s}`$ ）：

| 方案 | $`T_1`$ (s) | $`T_2`$ (s) | $`T_{\ge 3}`$ | $`T_{\mathrm{full}}`$ (s) | 占 $`T_{\mathrm{flight}}`$ |
|---|---:|---:|---|---:|---:|
| `P0` 一阶基线方案 | 48.708073 | 0.484500 | 未检出 | 49.192573 | 25.74% |
| `P1` 二阶精化方案 | 48.129105 | 2.101563 | 未检出 | 50.230667 | 26.28% |
| `P2` 多起点最优方案 | 48.129708 | 2.101563 | 未检出 | 50.231270 | 26.28% |
| `P_T1` 一阶极值方案 | 48.741927 | 0.553745 | 未检出 | 49.295672 | 25.79% |
| `P_T2` 纯二阶极值方案 | 48.115542 | 2.114438 | 未检出 | 50.229980 | 26.28% |

- **阶间权衡与净增益**：`P1` 相比 `P0`，一阶时长减少 $`0.578969\ \mathrm{s}`$ ，二阶协同增加 $`1.617063\ \mathrm{s}`$ ，总有效遮蔽净增 **$`+1.038094\ \mathrm{s}`$**，对主目标 M1 的覆盖率达 33.23%。
- **高阶可构造性见证**（`data/solutions/high_order_witnesses.json`，四组独立 40 维方案，不可与主方案叠加）：
  - `C3a`（3 阶，`FY2#1, FY4#1, FY5#1`）： $`T_3 = 0.6736875\ \mathrm{s}`$ ， $`T_{\mathrm{full}} = 6.235250\ \mathrm{s}`$
  - `C3b`（3 阶，`FY2#1, FY4#1, FY5#1`）： $`T_3 = 0.7121875\ \mathrm{s}`$ ， $`T_{\mathrm{full}} = 6.223875\ \mathrm{s}`$
  - `C4`（4 阶，`FY2#1, FY3#1, FY4#1, FY5#1`）： $`T_4 = 0.5361875\ \mathrm{s}`$ ， $`T_{\mathrm{full}} = 3.494681772\ \mathrm{s}`$
  - `C5`（5 阶，`FY2#1, FY3#1, FY3#2, FY4#1, FY5#1`）： $`T_5 = 0.032875\ \mathrm{s}`$ ， $`T_{\mathrm{full}} = 3.129843750\ \mathrm{s}`$
- **统一一阶口径横向基准**：在双圆盘精确解析核下重评估 4 组公开方案的固定决策向量（不打包第三方源码），`P0` 达 **$`48.707775\ \mathrm{s}`$**，显著领先 `B1`（ $`37.260114\ \mathrm{s}`$ ）、`B2`（ $`24.039017\ \mathrm{s}`$ ）、`B3`（ $`22.541219\ \mathrm{s}`$ ）和 `B4`（ $`21.978578\ \mathrm{s}`$ ），领先 `B1` $`11.447661\ \mathrm{s}`$ （+30.72%）。

## 快速上手

运行环境：Linux 或 WSL2，需安装 `g++`（支持 C++17 与 OpenMP）、`make` 及 `python3`（3.10+，所有求解与表格校验均仅依赖 Python 标准库）。Debian/Ubuntu 安装命令：

```bash
sudo apt update && sudo apt install -y build-essential python3
```

一键编译、全量回归验证与现场演示：

```bash
make build                          # 编译 build/joint_solver 与 build/numerics-check
make check                          # 运行 C++ 数学校验、Python 单元测试及全量物理求解回归
make demo                           # 现场运行 P0/P1/P2 的 Fine 档物理验算
```

更多常用命令：

```bash
make tables                         # 复现论文主要数值表至 build/tables/
make figures                        # 本地重新生成全部 7 张论文插图（PNG/PDF）至 build/figures/
./scripts/demo_live.sh --full       # 完整演示：候选池组装、高阶见证、收敛阶梯与横向基准
./scripts/demo_interactive.sh       # 交互式参数查看与方案对比控制台
python3 scripts/build_pool.py --quick                 # 缩减网格离线池快速冒烟测试（约 3 秒）
python3 scripts/refine_plan.py --solution P0 --steps 160  # 全物理坐标轮换精化
make clean                          # 清理 build/ 与 results_reproduced/
```

> **关于论文图件的说明**：为将 GPL-3.0 开源软件授权与在投稿件的图件版权清晰分离，本仓库不包含已渲染的论文原图文件。如需查看论文全部 7 张科研插图（图 1–图 7），请在本地运行 `make figures` 由 `scripts/generate_figures.py` 结合求解器与仓库数据重新生成（默认输出 PNG 与 PDF，可通过 `--formats png,pdf,tif,eps` 同步导出 600 dpi TIF 与 EPS；需 Matplotlib 3.10+、NumPy、fontTools、Noto Serif CJK SC 与 Liberation Serif，详见 [复现说明](docs/REPRODUCIBILITY.md#4-regenerating-figures)）。

## 仓库结构

| 路径 | 说明 |
|---|---|
| `src/joint_solver.cpp` | 核心 C++17/OpenMP 物理求解器：单球精确解析核 + 通用 $`r = k`$ 最小覆盖阶判定器 |
| `src/occlusion_exact.cpp`, `src/occlusion_exact.h`, `src/vec3.h` | 双圆盘精确遮蔽核与三维向量基础类型 |
| `src/numerics.hpp`, `src/intervals.hpp`, `src/intervals.py` | 独立可复用的多项式、三角函数极值与区间集合工具模块 |
| `configs/` | 物理场景共享参数（`problem_params.json`）与多档分辨率配置（`resolution_tiers.json`） |
| `data/solutions/` | `P0`–`P2`、`P_T1`、`P_T2`、高阶见证 `C3a`–`C5` 以及公开基准 `B1`–`B4` 的完整决策向量 |
| `data/pool/` | 平台级离线候选池（`l1_plans.json.gz`，25,000 条方案，0.63 MB）及清单 |
| `data/benchmark/`, `data/records/`, `data/tables/` | 完整归档实验记录（9,036 条阶间样本、8,951 条配对消融记录、代理开销与收敛阶梯数据） |
| `results_expected/` | `scripts/verify_results.py` 数值回归对比所用的冻结基准值 |
| `scripts/` | 编译、回归验证、离线池构建、物理精化、表格复现、交互式 CLI 及科研制图脚本 |
| `tests/` | C++17 数学核单元测试（`numerics_check.cpp`）与 Python 区间测试（`test_intervals.py`） |
| `docs/` | [复现说明](docs/REPRODUCIBILITY.md) 与 [现场演示指南](docs/LIVE_DEMO_GUIDE.md) |

## 核心求解器校验

`src/joint_solver.cpp` 与论文附录 A 所记录的求解器文件逐字节一致：

```text
sha256  105dca9ccbbef33b38aa691642134a18be9b7bf1a57ece4604a352e618e56aa9
```

默认编译参数为可移植配置（`-O3 -fopenmp -std=c++17`，不含 `-march=native`）。如需针对本机 CPU 测速，可使用 `ARCH_NATIVE=1 make build`。

## 引用与致谢

> The associated research manuscript is currently under review. Full bibliographic information will be provided upon publication.

引用本软件请使用 [CITATION.cff](CITATION.cff)。[GPL-3.0-only](LICENSE) 许可证适用于本团队原创软件代码，不延伸至在投稿件正文、渲染图件及横向基准所引用的第三方仓库。感谢 GPT、Gemini 与 DeepSeek 在研究讨论、程序开发、数值分析、制图与写作方面提供的辅助。

© 2026 25A Research Team · [GPL-3.0-only](LICENSE) · 维护者：[LinPhy](mailto:lin_phy@foxmail.com)
