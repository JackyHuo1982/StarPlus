# 星奕辅导公共教学库

[下载 Windows 家庭版或 Android 安装包](https://github.com/JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer/releases/latest)。选择 HomeEdition，在新建资料时自动加载下表内容。已有资料不会被覆盖。浏览题库不需要模型密钥。拍照辅导、语音和在线查询向量需要用户配置相应服务。

| 文件 | 数量 | 内容（按字段顺序） |
| --- | ---: | --- |
| bank.json | 14,272 | 题目 ID、学科、学段、题干、答案、解析、题型 |
| points.json | 3,767 | 考点 ID、学科、学段、名称、定义、易错点、策略 |
| nodes.json | 12,100 | 知识点 ID、名称、学科、学段 |
| links.json | 14,272 | 题目 ID、考点 ID |
| map.json | 3,767 | 考点 ID、首要知识点 ID |
| edges.json | 15,645 | 起点 ID、终点 ID、关系类型 |
| qv-*.bin 和 pv-*.bin | 18,039 | 题目向量与考点向量 |

每题对应一个考点，3,767 个考点均有直接配题。包含 14,220 道已发布的 open_taxonomy 题和 52 道新增原创题。原创题 ID 列在 extra.json 的 original_ids 中。家庭备份、内部题目、上传图片、密钥及个人学习记录不随包提供。

## 开发与核对

- 在主仓库根目录运行 `python -B packaging/catalog.py`，核对 manifest.json 的 SHA-256、记录数量、外键、向量 ID、维度与数值。构建使用本目录文件，无需访问私有备份或原数据库。
- extra.json 提供版本、难度、编码、教材定位及索引信息。detail.json 存储题干纯文本和内容哈希。levels.json 存储节点层级与年级细分。weights.json 按 edges.json 顺序保存权重。point_text.json 保留考点索引的原始文本。
- 向量按分片序号拼接。每条记录包含 36 字节 ASCII UUID 和 768 个小端 float32。使用不同嵌入空间时需重建对应索引。
- packaging/export_catalog.py 仅供维护者从已审核的本地数据库只读导出到新目录。更新数据前应重新核对来源许可、隐私、范围和清单。不要将整库备份放入此目录。

## 署名与许可

题库与考点采用[肖杨 cn-math-taxonomy](https://github.com/xiaoyang111222/cn-math-taxonomy)的 CC BY-NC 4.0 数据。知识图谱还采用 [Hao Liang 等 K12-KGraph](https://github.com/haolpku/K12-KGraph) 的 CC BY-NC-SA 4.0 数据。改编图谱按相同方式共享。仅限非商业用途。请保留[署名和许可声明](NOTICE.txt)。软件许可与数据许可分开适用。

## catalog.2 更新与验收

- 依据 [K12-KGraph 四科图谱](https://huggingface.co/datasets/lhpku20010120/K12-KGraph/tree/main/K12-KGraph/subject_specific_KG) 中的 appears_in，按相同学科、学段和同节或同章择取关联，章内没有可用相邻节点时匹配章标题中的已有概念。topic-evidence.json 逐条列出起点、终点、章节 ID 和章节名。1,047 条新边全部为 RELATED，表示教材位置相关，不表示先修或等价。原先修子图继续检查无环。关系建议可按章节复核。
- textbooks.json 随 Windows 导入。83 本书、1,422 条定位，Android 以 extra.nodes 中的 books 展示。只含索引字段，不含教材正文。
- 嵌入服务为 cn-beijing.maas.qianwenaiapi.com，模型 qwen3.7-text-embedding-flash，768 维。旧题索引未记录模型名，使用当前配置复算四道题及四个考点，余弦相似度均超过 0.995，据此标明兼容空间。未逐条重算旧向量。新增题使用同一模型。换成其他嵌入空间时请重建。
- 更新时在隔离资料中完成筛选和来源核对，再导出。保留章节证据及 NOTICE.txt，审核后重新计算 manifest.json，更新受审数量及验证用例。运行 python -B packaging/catalog.py 和 python -B tests/public_examples.py。导出脚本遇到索引模型名为空会停止，需要先在隔离副本核实身份。禁止从私人全库直接构建发行包。
