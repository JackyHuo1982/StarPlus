# 公共教学库维护

## 资料边界

发行输入取自经过审核的独立副本。只有可分发的试题、考点、图谱、向量和教材目录可进入 data。不得提交家庭库、照片、学习记录、密钥、完整数据库导出或来源不明的教材正文。

## 从已审核副本导出

使用包含 psycopg 的 Python。STARPLUS_DATA_ROOT 必须指向隔离副本，确认其数据库已经启动。构建既有快照时可跳过导出。

~~~powershell
$env:STARPLUS_DATA_ROOT = 'D:\review\isolated-profile'
python -B packaging/export_catalog.py ..\review-export
python -B packaging/review_snapshot.py ..\review-export --evidence data
~~~

导出使用只读事务，检查数据库实际目录。向量不足或未配置嵌入服务身份时会停止。中断时弃用未完成的输出目录，不将残留分片带到下一次导出。导出筛选首版已发布公共记录。已更新的题目需由维护者确认版本、题型、内容摘要与向量一致，再进行独立发布审查。

## 审查与冻结

1. 仅在证据与导出对应同一批资料时使用上例的 data 参数。新批次应提供审核目录，包括两份关系证据、NOTICE.txt、含标签及分组的 extra.json。新增关系逐项核实依据，保留原 UUID，相关关系不等于先修。
2. 核对输出的增减项、学科范围、内容质量、教材匹配和向量身份。传给 `--approve-counts` 的值须为本次人工审核过的完整键值清单。该参数在目标目录写入 manifest.json 并触发复验，失败恢复原清单。
3. 仅把审核过的文件纳入 data，更新 release/edition.json。执行下列检查。

~~~powershell
python -B packaging/catalog.py
python -B tests/public_examples.py
python -B -m unittest discover -s tests -p windows_test.py
python -B android/tests/home_edition.py
~~~

4. 使用[构建指南](./build.md)生成两个完整包和 Windows 增量升级包。比对新装与升级后资料，验证旧记录、变更冲突、回退和重启。
5. 将三个制品放在同一个隔离目录，核对发行说明，然后执行 `python -B scripts/edition.py <制品目录>`。审查生成的软件物料及校验摘要，最后执行 `python -B scripts/verify_release.py --offline --local <制品目录>`。禁止提交二进制安装包和签名材料。
6. 私有草稿需通过下载复验及双端实装工作流。发布前再核对草稿目标提交和每个附件，详见[发行流程](../release/)。
