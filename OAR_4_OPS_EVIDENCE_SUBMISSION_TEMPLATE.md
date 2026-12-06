# OAR-4 OPS 证据提交模板 — 生产数据库网络入口

> 使用说明：本模板由 **OPS 负责人** 填写（DBO 技术复核、SO 决策）。请复制为受控副本后填写，勿修改原始请求文件 `OAR_4_OPS_PRODUCTION_DATABASE_NETWORK_EVIDENCE_REQUEST.md`。所有未填写项保持 `PENDING`，**不得自行填入 PASS / ACCEPTED / APPROVED**，这些状态只能由审核/批准方给出。禁止填写真实密码、连接串凭据、私钥、Token；主机名可用脱敏标识但须可一一对应。

## 一、提交元信息（公共覆盖）

| # | 字段 | 填写内容 |
|---|---|---|
| 1 | 负责人角色 | OPS 负责人（PENDING） |
| 2 | 实际负责人姓名 / 内部责任标识 | PENDING |
| 3 | 提交日期 | PENDING |
| 4 | 证据来源（云控制台导出 / IaC 版本 / 工单 / 受控文档编号） | PENDING |
| 5 | 真实性核验方法 | PENDING |
| 6 | 受控存放位置（勿贴秘密正文） | PENDING |

> 以下每个 EV 子项还须附独立子项元信息（第五节），本公共元信息不替代。

## 二、EV-EXT-01 生产 / 只读副本 / 灾备 / 备份恢复 实例清单

### FACT / INFERENCE / UNKNOWN / N/A 分类

| 字段 | 内容 |
|---|---|
| FACT（由实际证据直接支持） | PENDING |
| INFERENCE（推导但未独立证实，标注依据） | PENDING |
| UNKNOWN（证据不足项，注明缺什么） | PENDING |
| N/A 及理由（如某类实例确实不存在，须附核验依据） | PENDING |

### 逐实例登记（行数按需扩展）

**不得将仓库 Compose 配置直接当作生产实例完整清单**；仓库无配置 ≠ 生产不存在。同一个实例如存在多个访问路径，须在 EV-EXT-02 分行记录。

| 脱敏唯一标识 | 环境类型（Prod 主 / Read Replica / DR / Backup Restore） | PG 主版本 | 逻辑库名 | 网络区域 | 责任团队 | 信息来源 | 核验日期 | 事实性质（FACT / INFERENCE / UNKNOWN / N/A） |
|---|---|---|---|---|---|---|---|---|
| PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |

**子项元信息（EV-EXT-01，独立追溯）**

| # | 字段 | 内容 |
|---|---|---|
| 1 | 证据编号 | EV-EXT-01 |
| 2 | 证据来源系统 | PENDING |
| 3 | 来源责任人 | PENDING |
| 4 | 生成日期 | PENDING |
| 5 | 版本 / 记录编号 | PENDING |
| 6 | 脱敏情况（PENDING / PASS / FAIL） | PENDING |
| 7 | 受控存放位置 | PENDING |
| 8 | 真实性核验方法 | PENDING |
| 9 | 实际核验日期 | PENDING |

---

## 三、EV-EXT-02 网络入口与安全控制

### FACT / INFERENCE / UNKNOWN / N/A 分类

| 字段 | 内容 |
|---|---|
| FACT | PENDING |
| INFERENCE | PENDING |
| UNKNOWN | PENDING |
| N/A 及理由 | PENDING |

### 逐实例登记（同一实例多访问路径分行）

| 脱敏实例标识 | DNS / Host | Port | 公网暴露（是/否 + 依据） | Security Group | Firewall | Source Whitelist | SSH Tunnel | Bastion | VPN | Port Forwarding | 云控制平面入口 | 临时访问路径 | 其他网络入口 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |

**子项元信息（EV-EXT-02，独立追溯）**

| # | 字段 | 内容 |
|---|---|---|
| 1 | 证据编号 | EV-EXT-02 |
| 2 | 证据来源系统 | PENDING |
| 3 | 来源责任人 | PENDING |
| 4 | 生成日期 | PENDING |
| 5 | 版本 / 记录编号 | PENDING |
| 6 | 脱敏情况 | PENDING |
| 7 | 受控存放位置 | PENDING |
| 8 | 真实性核验方法 | PENDING |
| 9 | 实际核验日期 | PENDING |

---

## 四、EV-EXT-03 配置覆盖链与完整性声明

### FACT / INFERENCE / UNKNOWN / N/A 分类

| 字段 | 内容 |
|---|---|
| FACT | PENDING |
| INFERENCE | PENDING |
| UNKNOWN | PENDING |
| N/A 及理由 | PENDING |

### 配置覆盖链逐项

| # | 问题 | 答复 | 证据标识 |
|---|---|---|---|
| 1 | POSTGRES_HOST 由谁 / 在何层注入 | PENDING | PENDING |
| 2 | DATABASE_URL 是否覆盖、由谁 / 在何层覆盖 | PENDING | PENDING |
| 3 | Secret Manager 动态注入（系统类型，不含值） | PENDING | PENDING |
| 4 | IaC（Helm / Terraform / Ansible）覆盖版本 | PENDING | PENDING |
| 5 | 部署配置层注入（平台类型） | PENDING | PENDING |
| 6 | 独立 DR 连接配置 | PENDING | PENDING |
| 7 | 运维手工覆盖连接地址的流程及留痕 | PENDING | PENDING |
| 8 | 防火墙及网络策略（与 EV-EXT-02 交叉引用） | PENDING | PENDING |
| 9 | 临时访问路径 | PENDING | PENDING |
| 10 | 备份恢复路径 | PENDING | PENDING |

### 完整性声明七问（是/否 + 可核验证据标识；**不得仅写"未发现其他入口"**）

> 必须明确回答：**是否有证据证明所有生产数据库实例和所有可能网络访问路径均已纳入清单？** 无法证明的部分必须保持 UNKNOWN。

| # | 完整性问题 | 答复 | 证据标识 |
|---|---|---|---|
| 1 | 是否枚举全部生产实例 | PENDING | PENDING |
| 2 | 是否包含所有只读副本 | PENDING | PENDING |
| 3 | 是否包含所有灾备实例 | PENDING | PENDING |
| 4 | 是否包含备份恢复环境 | PENDING | PENDING |
| 5 | 是否包含 SSH 隧道和跳板机 | PENDING | PENDING |
| 6 | 是否包含 VPN 和端口转发 | PENDING | PENDING |
| 7 | 是否确认无其他未登记入口（须可核验证据，如安全组全量导出、网络资产清单版本等） | PENDING | PENDING |

**子项元信息（EV-EXT-03，独立追溯）**

| # | 字段 | 内容 |
|---|---|---|
| 1 | 证据编号 | EV-EXT-03 |
| 2 | 证据来源系统 | PENDING |
| 3 | 来源责任人 | PENDING |
| 4 | 生成日期 | PENDING |
| 5 | 版本 / 记录编号 | PENDING |
| 6 | 脱敏情况 | PENDING |
| 7 | 受控存放位置 | PENDING |
| 8 | 真实性核验方法 | PENDING |
| 9 | 实际核验日期 | PENDING |

---

## 五、子项元信息通用说明

- 公共元信息（第一节）覆盖整个提交，但**每个 EV 子项还须填第五节的独立元信息表**；
- 来源责任人填写证据提供者角色（如 OPS 平台负责人、云资源管理员）；
- 版本 / 记录编号可填云控制台导出件编号、IaC commit/标签、工单号、受控文档版本等可追溯标识；
- 真实性核验方法写"云控制台直接导出 + 交叉核对 IaC 版本"、"现场 SSH 到跳板核验"等可复现方式；
- 所有证据仅存脱敏元数据，不含真实 Secret。

---

## 六、责任边界（必须区分，三层不等价）

| 层级 | 责任 | 产出 |
|---|---|---|
| OPS | 生产事实提交和真实性声明（实例、入口、覆盖链、完整性 7 问） | EV-EXT-01/02/03 ACCEPTED 的前置 |
| DBO | 数据库技术复核（实例类型、连接路径合理性、端口映射、覆盖链对迁移/应用的影响） | ACCEPTED 的必要条件 |
| SO | 正式决策（DEC-OAR4 批准范围、附加条件、复核周期） | DEC-OAR4 APPROVED |

**强制声明**
- EV 证据 `ACCEPTED` ≠ DEC-OAR4 `APPROVED`；
- DEC-OAR4 `APPROVED` ≠ 生产变更已获批（账号创建/GRANT/REVOKE 属后续独立变更审批）。

---

## 七、风险说明

PENDING（说明入口不完整、暴露面、覆盖链单点、临时路径失管等风险；无风险也须写明判断依据）

## 八、意见与签署

| 字段 | 内容 |
|---|---|
| OPS 完整性声明确认（第 7 问的证据佐证） | PENDING |
| 负责人意见（OPS） | PENDING |
| 审核人意见（DBO 技术复核 / SO 审核） | PENDING |
| 正式决定（PENDING / APPROVED / REJECTED；仅 SO 可填批准） | PENDING |
| 批准范围（精确到实例/环境/网络入口） | PENDING |
| 附加条件 / 持续控制条件 / 复核周期 | PENDING |
| 签署人（角色/责任标识） | PENDING |
| 签署日期 | PENDING |

> 提交后由登记方在 `OAR_4_5_6_GATE_1_EVIDENCE_INTAKE_REGISTER.md` 置 `RECEIVED`；审核通过才转 `ACCEPTED`，RECEIVED 不等于 ACCEPTED。
