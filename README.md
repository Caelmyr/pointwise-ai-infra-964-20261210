# Rowlens

Rowlens 管理嵌入重放记录、定点索引段和查询读端。无需安装依赖。

## 本机 Python 与常规发布

```bash
export PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1
python3.11 -m unittest discover -q
python3 -m rowlens --help
work=$(mktemp -d)
python3.11 examples/prepare.py "$work/input"
rl() { python3.11 -m rowlens --state "$work/desk" "$@"; }
rl source "$work/input/registry.json"
rl bench "$work/input/routine.json"
rl ingest routine "$work/input/routine-1.ndjson"
rl ingest routine "$work/input/routine-0.ndjson"
rl freeze routine
rl report routine
rl plan "$work/input/initial.json"
rl publish initial
rl plan "$work/input/ordinary.json"
rl publish ordinary
rl query legacy "$work/input/query.json"
rl query native "$work/input/query.json"
```

两读端可以查到自己实际采用的段。`rl active` 给出内容地址。用 `rl export <段内容地址> "$work/out.seg"` 拷一份文件，另一进程执行 `python3.11 -m rowlens query-file native "$work/input/query.json" "$work/out.seg"` 可以脱离工作台查索引。`trace` 支持按锚点、设备和分组筛查。另有只读 HTTP 入口 `python3.11 -m rowlens --state "$work/desk" serve`，默认端口 20520。

## 陪跑换批诊断与队列实际行交件（任务 964）

旧 `report`/`compare` 只聚合误差分布，两份窗可能完全相同却掩盖组内陪跑更换。`diagnose` 只配对同一 `rig/run/anchor`、模型/参考/槽位/宽度固定而陪跑不同的两侧观察，按 `Σ|坐标差|` 计算换陪跑移动量，严格超过 `--threshold`（默认 2 格）记超限，并要求 `--min-groups`（默认 3）个有效重放组才下 `verified`/`violation` 结论，否则 `inconclusive`；缺侧、参考不同、锚点移位、未换陪跑的配对逐条剔除。判定只用记录内容，窗名不参与。

```bash
rl diagnose east            # verified：6 组组内移动全 0（跨 run 的小状态变化不算）
rl diagnose west            # violation：lane0 的 run 0..5 共 12 个对照移动 4
rl diagnose routine --min-groups 2
```

`handoff` 消费 `{"source","planned","actual"}` 队列交接单：按当前源库逐条重算实际行，并把实际行稳定编为同尺度原生块（`--layout native`，默认；也可选 `flat`），随后走既有计划登记、内容寻址建段与原子指针提升。清单无效（未知行、源指纹不符、空/重复、序列号倒退）时直接失败并保留上一段。

```bash
rl handoff "$work/input/waiting.json" --name queue-actual-az --sequence 4
# waiting.json: planned [a,b] -> actual [a,z]（z 属另一尺度档）
# 生成原生段 blocks [[a] tier0, [z] tier1]，仅 native 读端提升；legacy 保留上一份 flat [a,b]
```

一键端到端验证（生成 `routine/east/west`、47 项流程断言、跨进程文件查询、重开复核、HTTP 冒烟与全部离线回归测试）：

```bash
bash examples/run_verification.sh            # 全新临时工作目录
bash examples/run_verification.sh /tmp/run   # 指定工作目录
```

完整事件结论、证据数字与手工步骤见 `docs/INCIDENT-964.md`；新增回归测试见 `tests/test_diagnose.py`、`tests/test_handoff.py`。

## 可选容器

`docker compose up --build` 启动只读查询服务。本机进程可向配置的工作目录发布 segment。
