# STAGE 17 / T4 / P3 / Phase 3D.3B.5 — PostgreSQL 16/17 pg_shdepend.deptype 版本差异与角色依赖查询最终校正报告

> 阶段性质：**Phase 3D.3B.4 的最后一次定点修订（只读调查 + 官方文档语义核对 + 文档/SQL 草案静态修订）**。不重新调查整个权限体系，不重做授权清单，不扩大授权范围，不进入数据库实施。
> 唯一目标：修正 ① PG16 与 PG17 的 `pg_shdepend.deptype` 版本差异（PG17 新增 `i`）；② `p` 被误补为当前有效类型；③ `i` 的版本适用范围；④ `t` 的正确语义与依赖方向；⑤ `t` 与当前 `refclassid=pg_authid` 角色依赖查询的关系。
> 本阶段**不创建 `bage_ro_audit`、不执行 GRANT/REVOKE/DDL/DML、不连接数据库、不读取业务数据行、不修改任何代码/配置、不执行 Git 写操作**。
> 结论标记：**FACT**（官方文档/文件/命令直接证据，标注来源与访问日期）/ **INFERENCE**（由 FACT 推导）/ **UNKNOWN** / **PENDING** / **BLOCKED** / **PASS（仅静态文档）**。
> 所有"通过"仅指**静态文档与 PostgreSQL 版本语义层面**，不代表数据库 ACL 实测通过或账号已落地。

---

## 1. 阶段范围与禁止事项

### 1.1 允许且实际执行的工作（FACT）

- 只读查看 Phase 3D.3B.3、3D.3B.4 报告与 `docker-compose.prod.yml`；
- 只读抓取 PostgreSQL 官方 16/17 `pg_shdepend` 系统目录文档并逐条核对 deptype 枚举（官方网站，无第三方来源）；
- 仅修订 deptype 版本定义、`p`/`i`/`t` 语义及其与当前角色依赖查询的关系，以及对应静态断言；
- 编写**不连接任何数据库/外部服务**的工作区外临时静态检查脚本。

### 1.2 禁止事项（本阶段全部遵守，FACT）

未执行：`CREATE ROLE`/`ALTER ROLE`/`DROP ROLE`、`GRANT`/`REVOKE`、`REASSIGN OWNED`/`DROP OWNED`、任何 DDL/DML、连接 PostgreSQL/Redis、目录在线查询或 ACL 探测、读取业务数据行、修改 `.env`/Docker Compose/应用与数据库配置、启停服务/容器/Worker、真实浏览器 E2E、依赖安装/升级/删除、业务/测试/迁移代码修改，以及任何 Git 写操作（add/commit/push/reset/checkout/clean/stash/restore/rebase/merge）。

### 1.3 冻结边界（FACT）

任务书第八节列出的 19 类已通过内容全部冻结，本报告**不重做、不扩张**：Git 基线与工作区、六表 SELECT 探测与列证据、`SELECT ... LIMIT 0`、`pg_auth_members` 查询及其 PG16/17 与 PG15 分版、roleid/member/grantor 与 admin/inherit/set 选项、成员关系≠继承、`pg_shdepend.dbid` 查询与 `dbid=0` 解释、`relacl`/`attacl` 区分、`pg_default_acl` 展开、`SET TRANSACTION READ WRITE` 模板、25006/42501 区别、回滚矩阵、A/B/A-PENDING/C=40/4/5/1、UNKNOWN/PENDING/BLOCKED 清单，以及 3B.4 中与本轮无关的静态断言。若发现冻结内容存在新的重大错误，仅可列为 FOLLOW-UP，不得自行扩大修订（本阶段未发现需升级的新错误）。

---

## 2. 执行前 Git 状态（只读，FACT）

| 检查项 | 基线要求 | 本轮实测 | 结论 |
|---|---|---|---|
| 当前 branch | `master` | `master` | PASS |
| 当前 HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | PASS |
| staged 文件列表 | 空 | `git diff --cached --name-only` 无输出 | PASS |
| tracked working tree 修改 | 历史 23 项保留 | tracked-modified 计数 **23**（与历史一致，未触碰） | PASS |
| untracked 文件列表 | 历史文件保留 | 3D.3B/3B.1/3B.2/3B.3/3B.4 等历史报告全部原位保留 | PASS |
| 3D.3B.4 报告实际路径 | 存在且只读 | `D:\Brand AI Growth Engine\STAGE_17_T4_P3_PHASE_3D_3B_4_POSTGRES_PROBE_DEPENDENCY_FINAL_CORRECTION_REPORT.md` | PASS |
| 目标 PG 主版本 | PG16 | [docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml) 第 6、21 行均为 `image: pgvector/pgvector:pg16` | PASS |

分支/HEAD 与基线一致，未触发停止条件；历史未提交文件未被覆盖、删除、移动、清理或重写。

---

## 3. Phase 3D.3B.4 原报告引用（FACT）

- [STAGE_17_T4_P3_PHASE_3D_3B_4_POSTGRES_PROBE_DEPENDENCY_FINAL_CORRECTION_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3B_4_POSTGRES_PROBE_DEPENDENCY_FINAL_CORRECTION_REPORT.md) — 本轮直接修订对象，其第 7 节 deptype 表（7.1/7.2/7.3）存在三类待修正表述（见第 10 节对照）。
- 上游只读引用：3D.3B.3 `..._3B_3_ACL_ROLLBACK_FINAL_CORRECTION_REPORT.md`、3D.3B.2、3D.3B.1、3D.3B、3D.3A 报告，原文均保留。
- 官方证据（本轮唯一外部来源，见第 4、5、7、8 节标注的 URL、章节与访问日期 2026-12-05）。

---

## 4. PostgreSQL 16 官方 deptype 定义（FACT，官方文档逐条核对）

- 来源：PostgreSQL 16 Documentation → **Chapter 53. System Catalogs → 53.48. `pg_shdepend`**
- URL：`https://www.postgresql.org/docs/16/catalog-pg-shdepend.html`
- 访问日期：**2026-12-05**（Asia/Shanghai）

PG16 官方列出的 `deptype` 子类型**恰好 4 个**：

| deptype | 官方符号 | 官方语义（直译要点） | referenced object 约束 |
|---|---|---|---|
| `o` | `SHARED_DEPENDENCY_OWNER` | 被引用对象（必须是角色）是依赖对象的 owner | role |
| `a` | `SHARED_DEPENDENCY_ACL` | 被引用对象（必须是角色）出现在依赖对象的 ACL（特权列表）中；owner 不再单列 ACL 条目（owner 已有 OWNER 条目） | role |
| `r` | `SHARED_DEPENDENCY_POLICY` | 被引用对象（必须是角色）被某个依赖的 policy 对象作为目标引用 | role |
| `t` | `SHARED_DEPENDENCY_TABLESPACE` | 被引用对象（**必须是表空间 tablespace**）被一个无存储关系（relation that doesn't have storage）作为其表空间引用 | **tablespace** |

官方原文同时声明（FACT）：

> "Note in particular that the current definition only supports **roles and tablespaces** as referenced objects."

即 PG16 当前定义中，被引用对象只可能是**角色**或**表空间**两类；其中 `o/a/r` 的被引用对象必须是 role，只有 `t` 的被引用对象是 tablespace。**PG16 官方清单不含 `i`，也不含 `p`。**

---

## 5. PostgreSQL 17 官方 deptype 定义（FACT，官方文档逐条核对）

- 来源：PostgreSQL 17 Documentation → **Chapter 51. System Catalogs → 51.48. `pg_shdepend`**
- URL：`https://www.postgresql.org/docs/17/catalog-pg-shdepend.html`
- 访问日期：**2026-12-05**（Asia/Shanghai）

PG17 官方列出的 `deptype` 子类型**恰好 5 个**：

| deptype | 官方符号 | 官方语义（直译要点） | referenced object 约束 |
|---|---|---|---|
| `o` | `SHARED_DEPENDENCY_OWNER` | 同 PG16：被引用角色是依赖对象 owner | role |
| `a` | `SHARED_DEPENDENCY_ACL` | 同 PG16：被引用角色出现在依赖对象 ACL | role |
| `i` | `SHARED_DEPENDENCY_INITACL` | **PG17 新增**：被引用对象（必须是角色）出现在依赖对象的一条 [`pg_init_privs`](https://www.postgresql.org/docs/17/catalog-pg-init-privs.html) 记录中 | role |
| `r` | `SHARED_DEPENDENCY_POLICY` | 同 PG16：被引用角色被依赖 policy 对象作为目标引用 | role |
| `t` | `SHARED_DEPENDENCY_TABLESPACE` | 同 PG16：被引用对象（必须是 tablespace）被无存储关系作为表空间引用 | **tablespace** |

PG17 同样保留"only supports roles and tablespaces as referenced objects"声明。**PG17 官方清单不含 `p`。**

`i` 的版本差异依据（FACT）：`SHARED_DEPENDENCY_INITACL` 条目在 PG17 文档 51.48 中存在，而在 PG16 文档 53.48 的枚举中**不存在**；其语义绑定到 `pg_init_privs` 目录（对象初始特权登记）。因此把 `i` 用于 PG16 的检查项属于跨版本误用。

---

## 6. 两个版本差异对照（FACT）

| 维度 | PostgreSQL 16（§53.48） | PostgreSQL 17（§51.48） |
|---|---|---|
| 有效 deptype 集合 | `o, a, r, t`（4 个） | `o, a, i, r, t`（5 个） |
| 是否含 `i`（INITACL） | **否** | **是（新增，关联 `pg_init_privs`）** |
| 是否含 `p` | 否（`p` 非 deptype 枚举） | 否（`p` 非 deptype 枚举） |
| 是否含 `m`/`R` | 否 | 否 |
| `o/a/r` 被引用对象 | role | role |
| `t` 被引用对象 | tablespace | tablespace |
| 被引用对象总类 | roles + tablespaces | roles + tablespaces |

结论（FACT，基于官方文档）：3D.3B.4 第 7.3 节"`o/a/i/r/t`（及 `p`）语义在 PG16 与 PG17 未发现差异"的说法**不成立**，必须废止；两版集合**不相同**，差异点就是 PG17 独有的 `i`。

目标生产/验证主版本为 **PG16**（compose 镜像），因此后续真实数据库验证的角色依赖检查以 **PG16 集合 `o/a/r/t`** 为准；PG17 仅作兼容性参考，**不得把 PG17 独有的 `i` 当作 PG16 检查项**。在 PG16 实例上若结果出现 `deptype='i'`，应视为异常/版本不符信号而非预期类型。

---

## 7. `p` 不属于当前有效类型的证据（FACT）

3D.3B.4 第 7.2 节末尾曾"补充"`p` = 系统 pin 并列为同一目录的有效枚举，该补充**废止**。官方证据：

1. PG16 §53.48 与 PG17 §51.48 的 deptype 枚举列表中**均没有任何 `p` 代码**，有效集合分别仅为 `o/a/r/t` 与 `o/a/i/r/t`（第 4、5 节逐条核对）。
2. 两版文档对 pin 的原文表述为：

   > "As in the `pg_depend` catalog, most objects created during initdb are considered 'pinned'. **No entries are made in `pg_shdepend` that would have a pinned object as either referenced or dependent object.**"

   即 "pinned" 是 initdb 系统对象的一种**保护属性描述**，其直接后果是这类对象**根本不会在 `pg_shdepend` 中产生记录**；它**不是** `pg_shdepend.deptype` 的一个可取值。
3. 因此：在针对 `bage_ro_audit` 的 `pg_shdepend` 角色依赖查询结果里，既不应把 `p` 列为预期 deptype，也无需为 `p` 设计处置分支；若结果集中出现字符 `p`，与官方当前定义不符，应作为异常调查，而不是按"系统 pin 依赖"归类。

纪律：不得把历史版本或 `pg_depend` 语境中的概念（pin/DEPENDENCY_PIN）移植为 `pg_shdepend.deptype` 的当前有效类型。本结论仅依据上述两份官方文档，未使用博客/论坛/第三方文章。

---

## 8. `t` 的正确依赖方向（FACT，修正项 2）

### 8.1 废止 3D.3B.4 的错误描述

3D.3B.4 第 7.2 节将 `t` 写为"**表空间对象引用该角色**"，并在检查方法中写"联 `pg_tablespace`（`spcowner`/ACL）识别表空间依赖"。该依赖方向**废止**——它把被引用对象错误地暗示为角色。

### 8.2 正确语义（官方原文）

PG16/PG17 对 `SHARED_DEPENDENCY_TABLESPACE (t)` 的定义一致：

> "The referenced object (**which must be a tablespace**) is mentioned as the tablespace for a relation that doesn't have storage."

依赖方向必须分清：

- **dependent object（依赖对象）**：一个没有存储的 relation（如视图、外部表等无存储关系）；
- **referenced object（被引用对象）**：一个 **tablespace**（属于共享目录 `pg_tablespace`），**不是 role**；
- 含义：该无存储关系在其表空间设置中引用了这个表空间对象。

强制澄清：

1. `t` 的 referenced object 属于 **`pg_tablespace`**，不是 `pg_authid`；
2. `t` **不是**角色 ACL，不表达任何角色特权；
3. `t` **不是**"表空间 owner 对角色的依赖"——owner 依赖由 `o` 表达，且 `o` 的被引用对象才是角色；
4. `t` 与角色成员关系无关，不得与 `pg_auth_members` 混淆；
5. 依赖方向是"**依赖对象 → 引用 → 表空间（被引用对象）**"，而非"表空间 → 引用 → 角色"。

---

## 9. 当前 `pg_authid` 角色查询与 `t` 的适用性关系（FACT/INFERENCE）

### 9.1 当前查询的过滤语义

3D.3B.4 第 9.1 节的 `pg_shdepend` 查询（本阶段冻结、不修改其 SQL）核心过滤为：

```sql
WHERE d.refclassid = 'pg_authid'::regclass
  AND d.refobjid = 'bage_ro_audit'::regrole
```

语义：只返回**被引用对象（referenced object）是 `pg_authid` 中 `bage_ro_audit` 这个角色**的共享依赖记录。即把 referenced object 限定为角色。

### 9.2 为什么 `t` 不可能出现在该查询结果中（INFERENCE，由官方 FACT 推导）

- 官方定义：`t` 的 referenced object **必须是 tablespace**（`refclassid` 对应 `pg_tablespace`），而当前查询硬性要求 `refclassid='pg_authid'`（角色）；
- 两者互斥，因此在该查询的有效结果集中 **`deptype='t'` 不应、也不能出现**；
- 故 **不得把 `t` 作为 `bage_ro_audit` 的角色依赖类型处理**，也不得在该查询的预期结果类型清单里列入 `t`。3D.3B.4 第 7.2 节把 `t` 与 `o/a/i/r` 并列为"角色依赖对照表"的一行，混淆了"通用目录类型集合"与"当前角色查询可能出现的类型集合"，本轮在第 7.5 节口径中纠正（见本报告第 10 节及下方适用范围表）。

### 9.3 当前角色查询实际可能涉及的 deptype（按目标 PG16）

| deptype | 是否可能出现在 `refclassid=pg_authid AND refobjid=bage_ro_audit` 结果中 | 依据 |
|---|---|---|
| `o` | 可能（角色拥有某些对象） | 官方：referenced 必须是 role |
| `a` | 可能（角色出现在对象 ACL） | 官方：referenced 必须是 role |
| `r` | 可能（角色被 RLS policy 引用） | 官方：referenced 必须是 role |
| `i` | **PG16 不可能**（该版本无此类型）；PG17 才可能（角色出现在 `pg_init_privs`） | 第 4/5 节版本差异 |
| `t` | **不可能**（referenced 必须是 tablespace，与 pg_authid 过滤互斥） | 第 8 节 |

即：**目标 PG16 的当前角色查询，预期 deptype 域仅为 `{o, a, r}`**；PG17 参考域为 `{o, a, i, r}`。两套域都**不含 `t`、不含 `p`、不含 `m/R`**。这是"当前查询可能类型集合"，不得与"目录通用类型集合（PG16 `o/a/r/t`、PG17 `o/a/i/r/t`）"混为一谈。

### 9.4 表空间依赖是否另建查询（不扩大范围）

- 表空间依赖与角色依赖是**不同检查目标**：前者 referenced object 是 `pg_tablespace`，后者是 `pg_authid`；
- 本轮**不**建立表空间依赖审计系统、**不**新增可执行查询，仅记录未来设计原则：若确需审计表空间依赖，应**单独**以 `pg_tablespace` 为被引用对象设计查询（例如过滤 `refclassid = 'pg_tablespace'::regclass`），并独立解读，**不得混入**当前 `bage_ro_audit` 角色依赖查询；
- 当前 3B.4 第 9.1 节查询的 SQL 文本（含 `dbid`、`pg_database` 关联、`dbid=0` 语义）**保持冻结不变**；本轮只修正文档对其结果类型域的描述，不改 SQL。

---

## 10. 本阶段修改前后对照（FACT）

### 10.1 第 7 节结构性修订（对应任务书第六节的目标结构）

| 子节（本轮口径） | 3D.3B.4 原表述（废止/修正） | 3D.3B.5 修正后 |
|---|---|---|
| 7.1 历史错误定义废止 | 仅废止 `m/R`、`r`=分区 | 扩大废止清单：`m/R`、`r` 旧解释、**"PG16/PG17 集合完全一致"**、**`t`=表空间引用角色的错误方向**、**`p` 作为当前有效类型的补充** |
| 7.2 PG16 官方定义 | 单张混用表 `o/a/i/r/t`（含 `i`） | **独立表，仅 `o/a/r/t`，不含 `i`** |
| 7.3 PG17 官方定义 | 未独立给出 | **独立表 `o/a/i/r/t`，`i` 关联 `pg_init_privs`** |
| 7.4 版本差异摘要 | "未发现差异"（错误） | PG16 无 `i` / PG17 含 `i`；两版均无 `p`；无 `m/R`；`t` 不属角色查询结果 |
| 7.5 当前角色查询适用范围 | 通用集合与查询预期混用 | 明确只针对 `pg_authid`；PG16 预期域 `{o,a,r}`、PG17 参考域 `{o,a,i,r}`，**`t` 不适用** |

### 10.2 三类具体错误的前后文本

| 项 | 3D.3B.4 原文（废止） | 3D.3B.5 正确文本 | 官方依据 |
|---|---|---|---|
| 版本集合 | "`o/a/i/r/t`（及 `p`）的 deptype 语义在 PG16 与 PG17 未发现差异" | PG16=`o/a/r/t`；PG17=`o/a/i/r/t`；差异为 PG17 新增 `i` | PG16 §53.48 / PG17 §51.48 枚举 |
| `p` | "`p` = 系统 pin……见 pg_shdepend 文档对 deptype 的定义" | `p` 非 deptype 枚举；pinned 对象不在 pg_shdepend 生成记录 | 两版 pinned 原文 |
| `t` 方向 | "表空间依赖（**表空间对象引用该角色**）"，联 `pg_tablespace(spcowner/ACL)` | "**依赖对象（无存储 relation）引用一个表空间对象**"，referenced 必须是 tablespace，非 role | 两版 `SHARED_DEPENDENCY_TABLESPACE` 原文 |
| `i` 范围 | 列入 PG16/PG17 通用表 | **仅 PG17**；PG16 无此类型，不得作为 PG16 检查项 | PG16 无 `i`、PG17 有 `i` |
| `r` | （3B.4 已修正为 Policy，本轮维持） | Policy 对象引用的角色，联 `pg_policy` | 两版 `SHARED_DEPENDENCY_POLICY` 原文 |

### 10.3 未改动项（冻结确认，FACT）

3D.3B.4 第 9.1 节 `pg_shdepend` 查询 SQL（含 `dbid`/`database_name`/`classid::regclass`/`objid`/`objsubid`/`refclassid`/`pg_get_userbyid(refobjid)`/`deptype` 与两个硬过滤）、第 8 节 `pg_auth_members`、第 4/5 节六表 SELECT 探测与列证据、第 11 节分类 40/4/5/1 等**逐字保留，本轮未编辑 3D.3B.4 文件**（本阶段只新增本报告）。

---

## 11. 冻结内容完整性检查（FACT）

逐项核对任务书第八节冻结清单，确认本阶段未触碰：

| # | 冻结项 | 本阶段是否修改 | 核对方式 |
|---|---|---|---|
| 1 | Git 基线/工作区 | 否 | 第 2 节只读命令 |
| 2-4 | 六表 SELECT 探测、列证据、`LIMIT 0` | 否 | 3B.4 文件未编辑；静态脚本回归断言其关键语句仍在 |
| 5-9 | `pg_auth_members`、PG 分版、roleid/member/grantor、三选项、成员≠继承 | 否 | 3B.4 第 8 节未编辑；回归断言 |
| 10-11 | `pg_shdepend.dbid` 查询、`dbid=0` 解释 | 否（SQL 冻结，仅修正文档类型域描述） | 第 9.4/10.3 节 |
| 12-13 | `relacl`/`attacl` 区分、`pg_default_acl` 展开 | 否 | 未涉及 |
| 14-15 | `SET TRANSACTION READ WRITE`、25006/42501 | 否 | 未涉及 |
| 16 | 回滚矩阵 | 否 | 未涉及 |
| 17 | A/B/A-PENDING/C = 40/4/5/1 | 否 | 回归断言数量恒等式 |
| 18 | UNKNOWN/PENDING/BLOCKED 清单 | 否（不升级） | 第 15 节延续 |
| 19 | 3B.4 中与本轮无关的静态断言 | 否 | 本阶段脚本为新增独立脚本，不改写 3B.4 脚本（该 TEMP 脚本已删） |

未发现冻结内容存在需升级的新重大错误，故无新增 FOLLOW-UP 之外的扩 range 修订。

---

## 12. 静态检查脚本及执行结果

### 12.1 脚本边界（FACT）

脚本位于工作区外系统 TEMP（`%TEMP%\ro_3d3b5_static.py`），仅用标准库读取**本报告** Markdown 文本做正则/集合断言：不导入任何数据库驱动、不连接 PostgreSQL/Redis/任何外部服务、不执行 SQL、不读取业务数据。验证后删除，不入库。

### 12.2 断言清单（对应任务书第九节 16 项，FACT）

1. PG16 定义块只含 `o/a/r/t`；
2. PG16 定义块不含 `i`；
3. PG17 定义块含 `o/a/i/r/t`；
4. PG17 的 `i` 定义正确（含 `SHARED_DEPENDENCY_INITACL` 与 `pg_init_privs`）；
5. PG16/PG17 当前有效定义块均不含 `p`；
6. 当前有效定义块不含 `m`/`R` 作为 deptype；
7. `r` 定义为 Policy 对象引用角色（含 `SHARED_DEPENDENCY_POLICY`/policy）；
8. `t` 定义为依赖对象引用表空间（含 "must be a tablespace" 语义、无存储 relation）；
9. 不再出现"表空间对象引用该角色/表空间引用角色"的错误方向表述（废止语境除外）；
10. 当前 `refclassid=pg_authid` 查询明确说明 `t` 不适用；
11. 不存在把通用 deptype 集合直接当成角色查询预期结果的表述（含 PG16 域 `{o,a,r}`、PG17 域 `{o,a,i,r}` 的区分）；
12. 授权分类仍为 A=40、A-PENDING=5、B=4、C=1；
13. 六表 SELECT 探测内容未被修改（本报告引用 3B.4 且关键 `LIMIT 0` 探测语句/证据列仍可对应）；
14. `pg_auth_members` 查询未被修改（roleid/member/grantor/三选项仍在冻结描述中）；
15. 不存在数据库写操作或 Git 写操作的执行记录（报告含未执行声明、无 GRANT/REVOKE/CREATE ROLE 可执行方案）；
16. 结论明确为静态文档验收，且未声称数据库权限验证通过。

### 12.3 运行结果（实测回填，FACT）

- 运行命令：`python "$env:TEMP\ro_3d3b5_static.py"`（工作目录 `d:\Brand AI Growth Engine`，仅读取本报告与 3B.4 报告 Markdown 文本，无任何数据库/网络连接）。
- 首轮运行 34/35 PASS、exit=1，唯一失败为断言 `06b`：脚本初版正则 `m\`?/\`?R` 过宽，把文件路径片段（如 `..._REPORT.md`）与 `PostgreSQL/Redis`、`GRANT/REVOKE` 等非 deptype 斜杠文本误命中为 `m/R`。经核对属**脚本匹配假设缺陷，非报告语义错误**（报告中真正的 deptype 符号仅为带反引号的 `` `m`/`R` ``，且全部处于否定/废止语境）。
- 修正方式：将匹配收紧为精确符号 `` `m`/`R` ``（不删除断言、不放宽否定语境判定、不修改报告语义），随后重跑。

### 12.4 实际运行结果（FACT）

修正后重跑输出：

```text
ASSERTIONS RUN: 35
PASSED: 35
FAILED: 0
RESULT: ALL STATIC ASSERTIONS PASS — PASS — 静态文档检查（非数据库权限验证）
EXIT=0
```

35 个断言覆盖任务书第九节 16 项要求（部分项拆为多条断言，如 `i` 定义、`t` 依赖方向、官方证据完整性等），全部通过，进程 exit code 为 **0**。该结果仅标记 **`PASS — 静态文档检查`**：证明本报告文本的 deptype 版本定义、`p`/`i`/`t` 语义、角色查询适用范围与冻结回归断言自洽且符合官方文档口径；**不构成、也不得表述为 `PASS — 数据库权限验证`**，本阶段未连接任何数据库。脚本为工作区外 TEMP 临时文件，验证后删除、不入库（见第 13 节）。

---

## 13. 文件变更清单（FACT）

| 文件 | 类型 | 说明 |
|---|---|---|
| `STAGE_17_T4_P3_PHASE_3D_3B_5_PG16_PG17_SHDEPEND_FINAL_CORRECTION_REPORT.md` | 新增（本报告，untracked） | 本阶段唯一仓库新增文件 |
| 3D.3B.4 及全部历史报告 | **未修改** | 仅只读引用；3B.4 第 7 节错误在本报告中以"废止+修正"方式纠正，不回写原文件 |
| 业务/测试/迁移代码、`.env`/`.env.e2e*`、Docker Compose、PG/Redis 配置 | 未修改 | 禁止项 |
| `%TEMP%\ro_3d3b5_static.py`（及如产生的调试文件） | 工作区外临时文件 | 验证后删除，不入库 |

历史 23 个 tracked-modified 与全部既有 untracked 原位保留，未被覆盖、删除、移动、清理或重写。

---

## 14. 未执行事项声明（FACT）

本阶段**未执行**：`CREATE ROLE`/`ALTER ROLE`/`DROP ROLE`、任何 `GRANT`/`REVOKE`、`REASSIGN OWNED`/`DROP OWNED`、任何 DDL/DML、PostgreSQL/Redis 连接、系统目录在线查询或 ACL/写/SELECT 实测、Alembic、schema/视图/Policy 创建；未读取任何业务数据行（外部访问仅限两份 PostgreSQL 官方文档页的只读抓取）；未修改 `.env`/Docker Compose/应用与数据库配置，未启停容器/服务/Worker，未创建账号或真实密码；未运行真实浏览器 E2E；未安装/升级/删除依赖；未执行任何 Git 写操作。报告内全部 SQL 与类型结论均为**未经数据库执行的静态草案/官方文档核对结果**，不构成数据库实测。

延续未关闭项（状态不升级，FACT）：5 张 A-PENDING、`users.email` PII-PENDING、`audit_logs.query` UNKNOWN、外部生产主机拓扑 UNKNOWN、KMS/Secrets Manager DEPENDENCY、迁移账号/对象 owner/默认 ACL DEPENDENCY、逐表 INSERT BLOCKED。

---

## 15. 最终结论及停止门禁

### 15.1 结论

**PASS WITH FOLLOW-UP — 静态校正完成，仍有外部证据依赖。**

本轮已依据 PostgreSQL 官方 16（§53.48）/17（§51.48）文档，在静态文档层面修正 deptype 版本差异（PG17 独有 `i`）、`p` 误列、`i` 版本范围、`t` 依赖方向及其与 `pg_authid` 角色查询的互斥关系；目标 PG16 角色查询预期 deptype 域明确为 `{o,a,r}`。但所有结论均为官方文档静态核对，**未在真实数据库回读验证**，且第 14 节外部证据依赖仍未关闭，故不给予无条件 PASS，更不构成数据库 ACL 实测通过。

### 15.2 进入 Phase 3D.3C 的门禁（延续，须单独书面授权）

须先关闭外部依赖（A-PENDING 定性、email PII、query 合规、生产主机清单、KMS、迁移账号、逐表 INSERT 约束），并在受控验证库（目标 PG16）按既定事务模板与本报告第 9.3 节类型域**真实执行**目录查询，留存实际 `deptype` 回读证据（PG16 结果不应出现 `i/t/p`），再谈生产实施。

### 15.3 停止声明

本阶段完成即停止：**不自行进入 Phase 3D.3C 或数据库账号实施阶段**，不创建 `bage_ro_audit`、不执行 GRANT/REVOKE、不连接数据库、不启动真实浏览器 E2E，等待人工验收与单独书面授权。

---

## 附：最终验收门禁自检（任务书第十一节）

| # | 门禁项 | 结果 | 依据 |
|---|---|---|---|
| 1 | PG16 deptype 独立列出 | PASS | 4 |
| 2 | PG16 不含 `i` | PASS | 4/6 |
| 3 | PG17 deptype 独立列出 | PASS | 5 |
| 4 | PG17 含 `i` | PASS | 5/6 |
| 5 | PG16/PG17 当前有效类型均不含 `p` | PASS | 7 |
| 6 | `m/R` 不再作为有效 deptype | PASS | 6/10.1 |
| 7 | `r` 正确定义为 Policy 对象引用角色 | PASS | 4/5 |
| 8 | `t` 正确定义为依赖对象引用表空间 | PASS | 8 |
| 9 | `t` 不再被描述为表空间引用角色 | PASS | 8.1/10.2 |
| 10 | `refclassid=pg_authid` 查询明确 `t` 不适用 | PASS | 9.2/9.3 |
| 11 | PG16/PG17 官方文档依据完整（版本/章节/URL/访问日期） | PASS | 4/5 |
| 12 | 六表 SELECT 探测未被修改 | PASS | 11/10.3 |
| 13 | `pg_auth_members` 查询未被修改 | PASS | 11 |
| 14 | `pg_shdepend.dbid` 查询未被意外修改 | PASS | 9.4/10.3 |
| 15 | 授权分类保持 40/5/4/1 | PASS | 11 |
| 16 | 未扩大任何表/列授权范围 | PASS | 1.3/11 |
| 17 | 静态检查通过 | PASS（静态文档） | 12 |
| 18 | 未连接数据库 | PASS | 14 |
| 19 | 未执行任何 DDL/DML | PASS | 14 |
| 20 | 未创建/修改数据库角色 | PASS | 14 |
| 21 | 未执行 GRANT/REVOKE | PASS | 14 |
| 22 | 未执行真实浏览器 E2E | PASS | 14 |
| 23 | 未执行 Git 写操作 | PASS | 2/14 |
| 24 | 历史未提交文件未被覆盖/删除/清理 | PASS | 2/13 |
