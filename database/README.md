# QA Diamond 数据库审核清单

开发、联调和运行均沿用已配置的 MySQL。2026-12-15 原业务库已完成 V22、V23 审核与升级，原 28 张业务表的记录与按转换规则计算的摘要一致。2026-12-17 完成 V24。2026-12-21 完成 V25。2026-12-22 完成 V26。**2026-12-27 原库已升级至 V27，校验通过。** Python 启动时校验版本和表结构，可核验完整的 V23 至 V27，不会对 MySQL 自动建表或升级。业务线与接口自动化需要 V24 或更高版本，项目与工作项的部门归属需要 V26 或更高版本，智能体评测需要 V27。

评测按部门授权，不区分业务角色。保留 V26 的 `qd_role.eval_permissions` 字段及存量值，业务逻辑不再读写。此次权限调整沿用 V27，无新增脚本或数据迁移。

遵循[项目约定](../AGENTS.md)。连接失败、缺表或版本不符时先核对原库配置及升级进度，禁止自行另启本地 SQL 服务、数据库容器、持久化 SQLite 或预览环境。不得在业务库写入测试数据。

## 执行路径

| 当前数据库 | 本次执行顺序 |
| --- | --- |
| 已核对的 Java V21 业务库 | 已超出日常增量保留范围，先核对 V21 备份和历史升级路径。不能跳过 V22 直接执行 V23 |
| 全新空库 | 只执行 [schema.sql](schema.sql)，已包含 V27 及之前的全部变更 |
| 已有 V22 的四张新表、部门树和毫秒时间列 | 先按归档脚本完成 [V23](legacy/mysql/V23__datetime_comments.sql)，核验后按下一行继续 |
| 已达 V23 | 停写并备份，执行 [V24](legacy/mysql/V24__api_automation.sql)，核验后按下一行继续 |
| 已达 V24 | 停写并备份，执行 [V25](legacy/mysql/V25__agent_evaluation.sql)，核验后按下一行继续 |
| 已达 V25 | 停写并备份，执行 [V26](migrations/V26__department_permissions.sql)，核验结构、归属与权限后按下一行继续 |
| 已达 V26 | 停写并备份，按下方审核范围核验旧关系及冲突，执行 [V27](migrations/V27__eval_department.sql) |
| 已达 V27 | 不重复执行全量或增量 |
| 旧 Python 平级部门试用库 | 先确认有四张新表且仅缺 `parent_id`，再执行[平级部门补丁](legacy/upgrade_department_tree.sql)及 V23 |
| 其他版本或升级中断 | 先核对现有结构和备份，暂停执行后续脚本 |

**全量与增量不能叠加。** 原库使用 MySQL 8.0.45、InnoDB 和 `utf8mb4_general_ci`。Flyway 仅记录 Java 时期的迁移，最后版本为 21。后续升级请查 `qd_setting` 确定实际版本。

## 版本规则

- **先提交设计，等待用户检查。** 在本地分支需求目录随设计列出新增或调整的表、用途、字段顺序、类型、空值、默认值、主外键、唯一约束、索引和存量数据影响。用户提出调整时先改设计并等确认，检查通过前不改代码、SQL 或原库。
- **设计通过即完成表结构审核。** 用户确认设计或要求按设计实现后，实现阶段同步更新增量、全量、检查用例及变更清单。除非用户明确暂缓，停写备份后直接对原库执行对应增量并记录结果，无需二次审批。超出设计的实质性变更先确认差异。
- 核对库版本、目标结构和发布记录。未使用且未发布的最新增量继续在原脚本修改。已使用或已发布的脚本不得回写，后续变更新增版本。部分执行先排查升级状态。
- [migrations/](migrations/) 只保留最近两个增量版本，另保留一份 [schema.sql](schema.sql)。当前为 V26、V27 和全量。V23、V24、V25 由迁移回归检查引用，原文件归档在 legacy/mysql。下个版本形成后，清理已复核且超出保留范围的旧增量，先检查升级依赖及测试引用。清理脚本时不得删除数据库中的旧表、历史记录或备份。
- 迁移前核对起点，成功后更新 `qd_setting` 的 `schema-version`。V22 至 V27 开头的检查会拒绝错序或重复执行。原 Java 的 `flyway_schema_history` 只用于核对历史，Python 不向其中追加记录。

```sql
SELECT setting_value FROM qd_setting WHERE setting_key = 'schema-version';
```

V21 尚无该记录。V22 至 V27 完成后分别为 `22`、`23`、`24`、`25`、`26`、`27`。若看到 `22-to-23`、`23-to-24`、`24-to-25`、`25-to-26` 或 `26-to-27`，表示脚本尚未全部完成，禁止启动服务或强制重放。

## V27 审核重点

[V27 增量](migrations/V27__eval_department.sql) 仅适用于完整 V26。停写后备份原库、原密钥和适配的程序。确认旧成员为空，最多有一条经审核且未关联门户项目的旧评测项目。逐条核对部门映射、依赖、历史内容及合并后的唯一性。遇到新增待删除记录、归属不一致、重复标识或模板合并风险，先停下核对。

| 表 | 变更 |
| --- | --- |
| `qd_eval_agent` | 直接引用部门，`(department_id, agent_key)` 唯一 |
| `qd_eval_revision` | 直接引用部门，`(department_id, kind, asset_key, version_no)` 唯一。评估器和评分卡模板按部门共享 |
| `qd_eval_action` | 直接引用部门，保留全部事件，包括没有智能体的历史操作 |
| `qd_eval_member`、`qd_eval_project` | 解除旧引用后依次删除。保留门户项目、账号部门授权及自动化业务线 |

三张保留表均按原业务线回填 `department_id`，逐主键核验后收紧非空约束并建立外键，再移除 `project_id`、`business_line_id` 及相关约束和索引。保留其余列的顺序和内容。启动时按 [V27 结构定义](../backend/qa_diamond/schema_v27.py) 检查。原库已核对 49 张业务表、458 列、73 个秒级 DATETIME 和 13 个 JSON 字段。2 个智能体、4 条版本资产、5 条操作均归属原部门，5 个业务线外键全部来自自动化。

## V26 审核重点

[V26 增量](migrations/V26__department_permissions.sql) 只适用于完整 V25。新增业务表 0 张，扩展以下 6 张表。保留旧项目授权、评测项目和评测成员表用于历史追溯，应用停止用它们判断权限。

| 表 | 变更和约束 |
| --- | --- |
| `qd_role` | 追加可空 JSON 权限集合和默认 1 的修订号。沿用角色标识主键与名称唯一约束，存量角色不自动授权 |
| `qd_project` | 来源 ID、外部 ID、同步时间允许为空。追加部门外键、修订号和更新时间。编号全局唯一，名称在同部门唯一 |
| `qd_workitem` | 追加独立部门外键、归属修订号及部门列表索引。空部门表示所有登录用户可见 |
| `qd_eval_agent`、`qd_eval_revision`、`qd_eval_action` | 原项目 ID 允许为空，新业务线外键回填后必填。增加线内标识和资产版本唯一约束、版本及操作查询索引 |

执行前核对存量授权、业务线冲突及目标项目身份。原库仅回填确认的两个项目和对应 5,567 条工作项，其余 15 个来源的 18 条工作项保持未绑定。历史评测数据按原项目所属业务线回填。完成后核对 51 张业务表、480 列、76 个秒级时间字段和 15 个 JSON 字段。日常变更项目部门不连带修改工作项。

## V25 审核重点

[V25 增量](legacy/mysql/V25__agent_evaluation.sql) 仅适用于完整 V24。脚本检查版本、39 张业务表、325 个字段、48 个秒级时间字段、6 个 JSON 字段、关联主键及新表不存在。执行中标记为 `24-to-25`，全部完成后才更新为 `25`。

| 新增表 | 用途 |
| --- | --- |
| `qd_dict_item` | 通用字典。初始化 3 种执行方式、4 种测试身份、8 个评测维度 |
| `qd_eval_project`、`qd_eval_member`、`qd_eval_agent` | 评测项目归属现有业务线，部门权限控制查看和建档，成员角色控制敏感操作 |
| `qd_eval_revision`、`qd_eval_link` | 保存智能体版本、用例、环境、数据、身份、评估器、评分卡与方案的版本和依赖 |
| `qd_eval_batch`、`qd_eval_trial`、`qd_eval_attempt` | 保存冻结清单、试验和逐次调用记录 |
| `qd_eval_evidence`、`qd_eval_judgement`、`qd_eval_action` | 记录证据、逐轮判分、审批、复核与幂等操作 |

本次新增 12 张表、145 列，未改变原表结构。已在停写后备份数据库及原密钥。升级前 53 张表共 13,836 行，逐表核对了结构、行数和数据摘要，只有版本标记从 24 更新到 25。升级后共有 51 张 `qd_` 业务表、470 列、75 个秒级 DATETIME、14 个 JSON 字段。11 张评测表初始为空，字典表 15 行。启动时校验字段、索引、外键和必要字典项，详见[结构检查](../backend/qa_diamond/schema_v25.py)。备份和逐表验证记录仅保存在本机。

## V24 审核重点

[V24 增量](legacy/mysql/V24__api_automation.sql) 只适用于完整 V23。开发前核对原库为 V23，当时没有 V24 目标表或已发布记录，因此在同一版本完成修订。原库现已执行 V24，后续表结构变更使用新版本。脚本检查版本、32 张业务表、261 列、39 个秒级 DATETIME、部门树和新表不存在，随后标记 `23-to-24`。新增 7 张空表及索引后更新为 `24`，不写入示例业务数据。

| 表名 | 归属与约束 |
| --- | --- |
| `qd_business_line` | 5 列。通过 department_id 引用现有部门，同一部门内名称唯一。创建与改名复用原审计表 |
| `qd_api_environment` | 11 列。业务线内名称唯一。公共地址、超时、公共参数与 `service_configs_json` 中按服务 ID 配置的地址和参数共用一个修订号 |
| `qd_business_service` | 5 列。服务归属业务线，线内名称唯一，改名保留 ID |
| `qd_api_case` | 8 列。用例归属业务线，线内名称唯一。首次发布前 `active_version_no` 为空，发布事务校验版本并切换生效版本号 |
| `qd_api_case_version` | 10 列。以用例 ID 和版本号为联合主键，引用同线服务和作者，保存模板、用例参数默认值、评审轨迹及发布时间 |
| `qd_api_scene` | 8 列。业务线内名称唯一。`case_ids_json` 按执行顺序引用 1 至 30 个同线用例，启动时锁定生效版本和服务 |
| `qd_api_report` | 17 列。一次执行一个环境，按原部门和业务线授权。场景、环境删除时置空对应外键，名称、版本和结果保留在脱敏快照中 |

同一环境可为不同服务指定独立地址，未指定时继承公共地址。同名参数按服务专属值、环境公共值、用例版本默认值的顺序取值。修改配置仅递增该环境修订号。服务端校验 JSON 内的服务和用例归属，不允许跨线引用。用例默认值随模板评审发布。执行报告不保存地址、参数值、用例默认值或请求及响应正文。

执行记录按内部唯一 `id` 查询，`(actor_id, request_id)` 唯一键防止重复启动。展示 ID 拼接北京时间年月日时分、连字符和至少四位的全局自增主键 `run_order`。按 `started_at` 和 `run_order` 倒序。完成后由 `passed_count` 和 `case_count` 计算通过、部分通过、失败及成功率。运行中、主动停止和逾期未回执的记录没有通过数。数据库检查版本阶段与发布时间、用例总数范围、执行状态与回执字段组合。

升级前已停写，完整备份 V23 数据库和原密钥。备份及校验记录仅在本机保留。升级后版本为 `24`，业务表共 39 张、字段共 325 个、秒级 DATETIME 共 48 个、原生 JSON 共 6 个。新增七张表初始为空。原库全部 46 张表共 13,821 行，逐表核对了建表语句、行数及按主键排序的数据摘要。仅 `qd_setting` 中的 `schema-version` 从 `23` 更新为 `24`，其余内容与备份一致。恢复旧版时请使用本次停写期间的备份，恢复前先处理升级后新增的记录。

启动时核对 V24 表、字段顺序、可空性、JSON 和时间字段、主键、唯一键、普通索引、外键及删除行为。若发现早期四表草案结构、部分升级或版本不符，请先核对备份及实际结构，禁止直接修改版本标记或强制重放。

```sql
SELECT COUNT(DISTINCT table_name) AS business_tables, COUNT(*) AS business_columns,
       SUM(data_type='datetime' AND datetime_precision=0) AS datetime_columns, SUM(data_type='json') AS json_columns
FROM information_schema.columns
WHERE table_schema=DATABASE() AND LEFT(table_name,3)='qd_';
```

## V23 审核重点

- 32 张业务表、261 个字段均有简短中文 COMMENT。全量文件中的 `/*! COMMENT ... */` 由 MySQL 执行，SQLite 会忽略。共 11 个显式索引。
- V22 沿用旧库毫秒格式。V23 把原有 36 列和 V22 的 3 列统一转成 `DATETIME`，按北京时间存储为 `YYYY-MM-DD HH:mm:ss`，截去不足一秒的部分。通过临时改列类型为 `VARCHAR(19)` 完成转换，避免直接将毫秒数解释成日历数字。
- `planned_finish` 和 `test_submission_date` 只表示日期，保留 `DATE`。数量、版本、筛选规则、历史 JSON 快照不做时间转换。Vue 和飞书既有接口仍按原协议传递时间。
- 项目和工作项的未知修改时间、已释放的执行锁、符合旧版全量规则的同步窗口起点从 0 转为 NULL。显式指定的纪元起点保留。初始角色和部门早期使用 1～4 排序，改为迁移时间。
- 为同步执行、执行日志和飞书提交各增一列同秒顺序，扩展原有的三个索引，按原毫秒先后保留排序。业务库原有账号、密码、项目授权和业务记录保留。升级后需重新登录并核对部门授权。

### 部门初始化

初始组织为「总部 → 通用中台事业群 → 研发效能部」，另有一级部门「行业应用事业群」。示例来自门户原型，正式使用前请按实际组织核对，管理员可改名、新增下级、调整上级。层级由上级关系决定，可继续扩展。若升级已有平级部门，保留原总部或创建一个总部，不推断各部门之间的业务归属。

### 新增表

| 表名 | 用途 | 兼容性 |
| --- | --- | --- |
| `qd_role` | 业务角色，名称去重 | 沿用 `qd_user.role_code` 的 DEV、QA、PM，系统管理权限继续使用 `admin_flag` |
| `qd_department` | 可扩展的组织树 | parent_id 自引用，只有总部没有上级。部门名称全局唯一 |
| `qd_user_department` | 用户与部门的多对多关联 | 关联用户和部门主键，管理员自动拥有全部部门 |
| `qd_session` | 服务端会话、过期时间 | 存储令牌摘要。原 Spring Session 不再使用，升级后需重新登录 |

### 保留的 28 张业务表

| 范围 | 表名 |
| --- | --- |
| 账号、项目授权、设置、审计 | `qd_user`、`qd_user_project`、`qd_setting`、`qd_audit` |
| 历史来源与项目范围 | `qd_source`、`qd_project`、`qd_project_scope` |
| 工作项及关联 | `qd_workitem`、`qd_relation`、`qd_unavailable_relation` |
| 需求字段及个人视图 | `qd_requirement_field_config`、`qd_requirement_list_preference`、`qd_requirement_follow_query` |
| 历史任务与执行 | `qd_job`、`qd_checkpoint`、`qd_run`、`qd_run_project`、`qd_run_log`、`qd_execution_lock` |
| 连接器与飞书写入 | `qd_connector`、`qd_feishu_document`、`qd_feishu_requirement_export` |
| 历史映射和快照 | `qd_connector_mapping`、`qd_feishu_requirement_snapshot`、`qd_feishu_requirement`、`qd_feishu_requirement_mapping`、`qd_feishu_table_mapping`、`qd_yunxiao_feishu_mapping` |

## 历史 SQL

[legacy/](legacy/) 只存放历史迁移回归和旧预览兼容所需的资料。日常升级只查看 `migrations/`，禁止把两个目录混合批量执行。

- [通用文件](legacy/common/) 保留原 V1 至 V21 迁移。早期[平级部门草案](legacy/flat_departments_draft.sql)单独归档，缺少完整组织树和会话表。
- [MySQL 测试资料](legacy/mysql/) 与通用文件一起供 `backend/check_mysql.py` 重建 V21。该回归检查仍需要 [V22](legacy/mysql/V22__roles_departments_sessions.sql) 作为中间步骤，以验证最终结构与全量建表一致。旧库中的 Quartz、Spring Session 等框架表保持原状，新库无需创建。
- V12、V14、V19 包含旧 Java 数据处理，没有独立 DDL。历史 SQL 不能代替业务数据备份。

## 上线与回退

1. 只读核对目标库版本、账号、项目授权、需求、缺陷、关联、执行记录和时间样本。预留表重建空间与停写窗口，确认原库外键列和新表使用相同字符集与排序规则。需要演练时使用已获授权的独立副本。
2. 按已通过的设计核对运行任务和停写条件，停止旧后端，备份原数据库和原加密密钥。使用 MySQL 8.0.16 及以上版本，在选定库的同一连接中依序执行脚本。账号须具备相应 DDL、数据更新和临时表权限。遇错立即停，禁止忽略错误继续执行。
3. MySQL DDL 隐式提交。失败时保留错误和已执行位置，按备份恢复后再试。回退 Java 需同时恢复兼容的数据库和密钥。
4. 核实版本与已审核目标一致，再启动 Python，检查登录、权限和业务数据。启动时会将中断的飞书写入标为失败。同一业务库同时只运行一个后端。具体步骤见[开发与运行](../README.md#开发与运行)。

仅当用户明确要求使用本地容器演练时，才可向 `backend/check_mysql.py` 传入 `--allow-local-mysql`。此脚本会启动临时 MySQL 容器并写入样本数据，不能用于业务库升级。
