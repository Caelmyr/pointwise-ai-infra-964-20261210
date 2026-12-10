# 探针与索引交件

源库含 `model` 和 `rows`。一行由 `key` 及四个有符号整数 `features` 组成，活动源库按内容寻址。同一个源库既提供锚点参考，也提供实际重建的索引行。L1 定点向量的绝对值和为 100。每个源行归入一个尺度档。

每个重放台登记 `name`、`model`、源指纹 `source`、允许的 `rigs` 和 `peers`、固定 `width`。两种陪跑材料是实际源库中存在的行。日志每行是一项 `bench`、`model`、`rig`、`run`、`anchor`、`peer`、`side`、`width`、`slot`、`reference` 和 `observed`。`run` 是工作台锁定锚点的重放组号，`side` 是该组的第几条观察。从同一 rig、run、anchor、side 的重试不会提供新的观测。有冲突的分片整片拒绝。独立报告和原始证据需要封存后读。现有报告包含每设备、每组、锚点及陪跑等切片。

发布计划含 `name`、`model`、源指纹 `source`、`layout`、`groups`、`sequence`。`flat` 段一组逐条存储，可供两个读端使用；`native` 段含一个或多个紧凑块，同一个块内要求同一源尺度档。序列号在每个实际采用的读端递增。同样段可重试。指针更新由一次原子替换完成。

查询请求含 `model`、四整数 `vector`、`limit`、`allow`。空 `allow` 表示查询所有行。按点积分数降序、行键字典序升序取回相应行。HTTP 可用 `GET /index/{reader}`、`POST /query/{reader}`、`POST /score/{reader}/{key}`。文件读取命令使用与线上一致的段校验及点积实现。
