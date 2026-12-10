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

## 可选容器

`docker compose up --build` 启动只读查询服务。本机进程可向配置的工作目录发布 segment。
