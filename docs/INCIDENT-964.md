# 964 事件：陪跑条目更换疑点的探针核验与交件

本文档记录对 Rowlens 短探针证据的核查结论、判定规则、可复核命令，以及本轮索引段的交付策略。
所有结论均由 `examples/prepare.py` 生成的 `routine`/`east`/`west` 原始分片经冻结窗封存后计算；
判定只依赖记录内容，窗名（`routine`/`east`/`west`）不参与任何分支判断（有回归测试固定）。

## 1. 疑点与旧报表的盲区

`examples/prepare.py` 生成同一源库 `usearch-v5`（内容指纹
`5b16790b3ad45c23f36df342e969f3be4a75d8cb274d2aca1e848403e0766262`）上的三个冻结窗：

| 窗 | 重放组 | 封存摘要 |
| --- | --- | --- |
| `routine` | run 0–1（2 组，每组 2 锚点 × 2 侧 = 8 条） | `3e2e2fc50139dc24e45f9231a937cc522291221e7b2321e968dda148f9436420` |
| `east` | run 0–5（6 组，24 条） | `abba02e249e4b1506cf451cbf2bf95f99b58424c618d39e27a3b1f9e97740130` |
| `west` | run 0–5（6 组，24 条） | `9c57b9a1f65753634f8704779a52bf789481d612c977454b257b4da0dbdb5ada` |

对 `east` 与 `west` 运行旧报表对照：

```bash
rl compare east west
# {"same_totals": true, "same_counts": true, "changed_views": [],
#  "before_status": "within-control-band", "after_status": "within-control-band"}
```

逐坐标误差直方图、`error_l1`（每条恒为 2）、归一化总量（恒为 100）、各锚点/陪跑/分组切片
以及 `runs` 侧计数全部相同——这正是值班员看到的“两份冻结报告一模一样”。旧聚合计数不保留
“同一组内两条陪跑事实如何配对”，因此无法识别陪跑条目更换。

## 2. 有效对照规则与新诊断

新增 `rowlens.probes.diagnose.diagnose_companions` 与 CLI `rl diagnose <bench>`：

1. 只配对同一设备 `rig`、同一锁定重放组 `run`、同一原锚点 `anchor` 的两条侧观察
   （身份键 `(rig, run, anchor, side)`，重试去重与冲突拒绝沿用 `probes.record.ingest`）。
2. 配对两侧必须固定 `model`、`reference`（与源库规范化一致，封存时已强制）、锚点槽位 `slot`、
   块宽 `width`，且 `peer` 是两个不同的陪跑条目。
3. 移动量 `movement = Σ_i |observed[side=1]_i − observed[side=0]_i|`（四个坐标，向量共 100 格）。
   运维带为 **2 格，严格大于才判超限**（`--threshold` 默认 2）。
4. 缺侧（`missing_side`）、参考不同（`reference_mismatch`）、锚点移位（`anchor_position_shift`）、
   宽度/模型不一致、两侧实为同一陪跑（`companion_not_changed`）的配对一律剔除并逐条列因，
   不计入有效对照。
5. 结论三态：`verified`（核验完成，有效组全部在带内）、`violation`（出现违规）、
   `inconclusive`（无法下结论）。至少要有 `--min-groups 3` 个不同 `(rig, run)` 组贡献有效对照；
   不足 3 组时即使出现超带配对也只给 `inconclusive`，但超带发现仍完整保留。

重复发送、两个分片分开到达、结果反序都先经过 `ingest`/`fold_runs` 的规范化合并；
回归测试与端到端脚本 C6 证明三种到达方式得到同一封存摘要与完全相同的诊断 JSON。

## 3. 核查结论：哪台设备的哪些组超限

对 `/tmp` 验证台（任何全新工作目录结果相同，输入与脚本均确定性）运行：

```bash
rl diagnose east
rl diagnose west
rl diagnose routine --min-groups 2   # routine 只有 2 个重放组，按生产默认 3 组规则它是 inconclusive
```

| 窗 | 判定 | 有效组/对照 | 超带组/对照 | 最大移动 | 设备与超限组 |
| --- | --- | --- | --- | --- | --- |
| `routine`（默认参数） | `inconclusive`（仅 2 组，不足 3） | 2 / 4 | 0 / 0 | 0 | `lane0` 全部对照移动 0；健康探针本身无异常 |
| `routine --min-groups 2` | `verified` | 2 / 4 | 0 / 0 | 0 | — |
| `east` | **`verified`（核验完成，未发现超限）** | 6 / 12 | 0 / 0 | 0 | `lane0` run 0–5 组内两陪跑读数完全相同 |
| `west` | **`violation`（出现违规）** | 6 / 12 | 6 / 12 | 4 | **设备 `lane0` 的 run 0、1、2、3、4、5 全部超限** |

关键方向与可复核观测（`west`，方向定义为 `observed[side=1] − observed[side=0]`，
即 `peer-d` 事实相对 `peer-c` 事实；每条记录都带两侧原始向量与参考向量）：

- run 0 / anchor `a`（slot 0，reference `[60,20,20,0]`）：
  peer-c 观测 `[61,19,20,0]`，peer-d 观测 `[59,21,20,0]`，
  Δ `[-2,+2,0,0]`，逐轴移动 `[2,2,0,0]`，总量 **4 > 2**。
- run 0 / anchor `b`（slot 1，reference `[20,60,0,20]`）：
  peer-c `[19,61,0,20]`，peer-d `[21,59,0,20]`，
  Δ `[+2,-2,0,0]`，总量 **4**。
- run 1 起符号整体反转（如 run 1 / anchor a：Δ `[+2,-2,0,0]`），与陪跑批次在组间交替带动
  同一锚点输出的现象一致；run 2–5 按 run 奇偶重复 run 0/1 的两种方向。

`east` 的 ±2 坐标摆动只发生在**不同 run 之间**（run 0 状态 `[61,19,…]`、run 1 状态
`[59,21,…]` 交替），同一 `(rig,run,anchor)` 内两个陪跑读数移动为 0。按约定这属于允许的
小组运行状态变化，不能用跨组整体偏移给设备定性；新诊断据此把 `east` 清为核验完成，
而把组内陪跑配对移动恒为 4 的 `west` 定为真实超限。

值班员处置含义：`west` 窗对应的 `lane0` 陪跑材料批次发生了有效更换并带动锚点输出，
该设备/批次的探针结论不能作为嵌入服务健康的放行依据；`east`（以及 `routine` 的探针链路）
证明冻结、分片合并、封存与查询链路本身正常。诊断不依赖窗名，换名重放结论不变
（`tests/test_diagnose.py::test_verdict_does_not_depend_on_window_name`）。

## 4. 发布决策：保留“实际到场行的同尺度原生块”能力

本轮选择实现并交付**策略 B：按当前确实到场的行重新投影、按尺度档编为同尺度原生块**
（新增 `rowlens.segments.handoff` 与 `rl handoff`）。生产上保留的能力是：

- 紧凑的 `RNB1`/`RNP1` 原生块装载（同块同尺度档、带目录与块内容哈希），由 `native` 读端立即采用新范围；
- `legacy` 旧读端继续查询上一份可兼容的平面段，指针更新仍是一次原子替换、序列号单调；
- 已登记的手工 `rl plan` + `rl publish`（flat/native）原样可用。

`waiting.json` 复验的队列替换（计划行 `a,b`；交文件前第二个工作位置从同一源库另一尺度档
收到 `z`；实际行 `a,z`）中：源库尺度档为 `a`/`b` → tier 0（L1 质量 10），`z` → tier 1
（质量 40，归一化 `[20,0,60,20]`）。handoff 不沿用为 `b` 预排的 `[a,b]` 块，而是按实际行
稳定分档：**块 0 = tier 0 `[a]`，块 1 = tier 1 `[z]`**，生成 sequence 4 的原生段
`11f9e7a4d0575730d7e82f8157732488b2349861f1a0ab5e786909f8f0eb9c8e`。

同一次验证台的采用结果（两次独立运行内容地址完全一致）：

| 读端 | 采用段 | 布局/序号 | 范围 | `query.json`（vector `[0,0,5,0]`）命中 |
| --- | --- | --- | --- | --- |
| `legacy` | `7f615dfa7ffd66edf4d67045c3a894960f9fa3e6d0c47327e20dcb53d7ad4d2d` | flat / seq 1（`initial`） | `[a,b]` | `a=100, b=0`（仍读旧 b，不读 z） |
| `native` | `11f9e7a4d0575730d7e82f8157732488b2349861f1a0ab5e786909f8f0eb9c8e` | native / seq 4（`queue-actual-az`） | `[a,z]` | `z=300, a=100`（新段真实含 z，无 b） |

前置基线：`initial` flat seq1 `7f615dfa…`（两读端）→ `ordinary` native seq2
`4cbe4992fa5efcb2e272588d4126cbcaef41db3bbf29d6b6573934d3edfc4654`（仅 native）→
健康 handoff `healthy-ab` native seq3 `02be574abf61a66427f7982f4eb95734624c852ed2b2b46cf1e7764290fae810`
（`[a,b]` 单 tier0 块）→ 队列替换 seq4 如上。

安全护栏均有断言：

- 手工把 `[a,z]` 塞进同一个原生组（仍按 `b` 的同质块思路预排）会被
  `Plan.prepare` 以 `manually selected native block mixes scale tiers` 拒绝，计划不落盘、指针不变；
- 实际行含源库不存在的 `q` 时 handoff 报 `unknown vector q`，暂缓发布，指针与上一段保持；
- 清单源指纹与当前源库不一致、空/重复实际行、序列号倒退都会拒绝；
- 原生段文件被 `legacy query-file` 装载时以退出码 2 拒绝（`legacy reader can only adopt flat segments`）；
- 导出的段文件 SHA-256 等于段内容地址，`rl audit` 逐条比对当前源库向量与行序，
  `rl block <seg> 0/1` 可复核两个块的 tier、成员与系数；
- 全新进程重开同一状态目录后，两读端查询与上表一致；只读 HTTP 入口
  `GET /index/{reader}`、`POST /query/{reader}` 同样返回各自采用段。

如果生产更看重“旧读端立即获得新范围”，同一 handoff 命令加 `--layout flat`
即可把实际行 `[a,z]` 逐条重算为单个平面段并同时提升两个读端；本轮按任务要求只交付一种策略
（原生同尺度块），手工 flat 发布链路保持可用。

## 5. 可直接运行的验证步骤

一键脚本（生成数据 → 全流程断言 → 70 个离线回归测试）：

```bash
bash examples/run_verification.sh                 # 每次使用新的 /tmp/rowlens-verify.XXXXXX
bash examples/run_verification.sh /tmp/my-run     # 或指定全新工作目录
```

脚本结束时打印 `Checks: 47/47 passed`、`Ran 70 tests ... OK` 与
`ALL VERIFICATION STEPS PASSED`，机器可读明细在 `<work>/verification-report.json`。

等价的手工步骤（Python 3.11，无第三方依赖、无需联网）：

```bash
cd /workspace
export PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1
work=$(mktemp -d)
python3.11 examples/prepare.py "$work/input"
rl() { python3.11 -m rowlens --state "$work/desk" "$@"; }

# 健康案例：冻结探针 + 旧报表 + 新诊断
rl source "$work/input/registry.json"
for b in routine east west; do rl bench "$work/input/$b.json"; done
rl ingest routine "$work/input/routine-0.ndjson"
rl ingest routine "$work/input/routine-1.ndjson"
rl freeze routine
rl report routine
rl diagnose routine --min-groups 2          # verified, movement 全 0
rl diagnose routine                        # 默认 3 组规则下 inconclusive（仅 2 组）

# 旧报表对照：east/west 完全相同
for b in east west; do
  rl ingest "$b" "$work/input/$b-0.ndjson"
  rl ingest "$b" "$work/input/$b-1.ndjson"
  rl freeze "$b"
done
rl compare east west
rl diagnose east                            # verified（6 组，移动 0）
rl diagnose west                            # violation：lane0 runs 0..5，12 对照移动 4

# 健康一轮发布（手工登记发布仍可用）+ 实际查询 + 另一进程装载文件再查
rl plan "$work/input/initial.json" && rl publish initial
rl plan "$work/input/ordinary.json" && rl publish ordinary
rl query legacy "$work/input/query.json"
rl query native "$work/input/query.json"
rl active
rl export <native段内容地址> "$work/ordinary.seg"
python3.11 -m rowlens query-file native "$work/input/query.json" "$work/ordinary.seg"

# waiting.json 队列替换：按实际行 a,z 交同尺度原生段
rl handoff "$work/input/waiting.json" --name queue-actual-az --sequence 4
rl active
rl query native  "$work/input/query.json"   # z=300, a=100，段 11f9e7a4…
rl query legacy  "$work/input/query.json"   # 仍为 initial 平面段：a=100, b=0
rl score native  "$work/input/query.json" z
rl audit 11f9e7a4d0575730d7e82f8157732488b2349861f1a0ab5e786909f8f0eb9c8e
rl block 11f9e7a4d0575730d7e82f8157732488b2349861f1a0ab5e786909f8f0eb9c8e 1
rl export 11f9e7a4d0575730d7e82f8157732488b2349861f1a0ab5e786909f8f0eb9c8e "$work/queue.seg"
python3.11 -m rowlens query-file native "$work/input/query.json" "$work/queue.seg"
python3.11 -m rowlens query-file legacy "$work/input/query.json" "$work/queue.seg"  # 退出码 2

# 离线回归测试
python3.11 -m unittest discover -q
```

新增回归测试：`tests/test_diagnose.py`（三态判定、2 格边界、缺侧/同陪跑/移位/参考/宽度/模型
剔除、3 组门槛、方向留存、窗名无关、分片乱序重复不变、CLI）与
`tests/test_handoff.py`（a,z 分档双块、读端分化、导出文件复核、未知行暂缓、源不符/重复/
空清单、序列号单调、CLI 往返）。

可选 HTTP 只读入口（沿用同一发布台状态）：

```bash
python3.11 -m rowlens --state "$work/desk" serve --port 20520
curl -s http://127.0.0.1:20520/index/native
curl -s -X POST http://127.0.0.1:20520/query/native -H 'content-type: application/json' \
  --data @"$work/input/query.json"
```
