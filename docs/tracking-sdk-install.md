# 第一方追踪 SDK 安装说明（P4-M14）

本项目的追踪 SDK 是轻量、无侵入的第一方脚本，用于采集页面浏览、会话开始、自定义事件与业务转化事件。
它不需要改造站点现有架构，也不需要引入任何第三方统计服务。

## 1. 获取追踪属性

1. 登录后台，进入「追踪归因」页面（`/tracking`）。
2. 选择品牌，在「追踪属性」中创建属性，填写允许上报的域名（如 `example.com`、`shop.example.com`）。
3. 复制生成的嵌入代码。公开 tracking key（`pk_...`）只是公开标识，**不是**管理凭证或密钥。

## 2. 嵌入代码

```html
<script async
        src="https://your-api-host/api/v1/tracking/sdk.js"
        data-tracking-key="pk_xxxxxxxxxxxxxxxxxxxxxxxx"></script>
```

- 必须把 `https://your-api-host` 换成你自己的后台 API 域名。
- 允许域名必须包含站点域名；未配置白名单时上报会被拒绝（fail-closed）。
- 脚本使用 `async` 加载，失败或被拦截不会影响宿主页面加载。

## 3. 自动采集

安装后自动上报：

- `session_start`：会话首次进入；
- `page_view`：首次进入与 SPA 路由切换（SDK 会监听 `pushState` / `replaceState` / `popstate`）；
- UTM：从当前地址或本次会话首次落地地址读取 `utm_source` / `utm_medium` / `utm_campaign` / `utm_content` / `utm_term`。

匿名 `visitor_id` 与 `session_id` 保存在浏览器 localStorage，会话闲置 30 分钟后新开。

## 4. 自定义事件与转化

```js
// 自定义行为事件
BageTracker.track("pricing_view", { plan: "pro" });

// 业务转化（需要在后台「转化目标」中配置同名事件才会计为转化）
BageTracker.conversion("signup", { plan: "pro" });

// 携带转化金额（仅在转化目标的价值配置为「取事件提供值」时生效）
BageTracker.conversion("purchase", { plan: "pro" }, 199);
```

`metadata` 只支持扁平标量（字符串/数字/布尔），最多 20 个字段，且不允许敏感字段。

## 5. 同意管理

```js
// 站点在用户同意后再启用追踪
BageTracker.consent("granted");
BageTracker.consent("denied"); // 立即停止采集
```

需要强制先取得同意时，在嵌入标签上加 `data-require-consent="true"`；未获得同意前 SDK 不会上报任何事件。

## 6. 重置匿名标识

```js
BageTracker.reset();
```

清除本地 visitor/session 标识，之后的访问会被视为新访客。

## 7. 隐私边界

- 不采集密码、表单内容、支付信息、证件号、联系方式等敏感信息；
- 不保存完整 IP（限流只用进程内随机盐哈希，不落库、不写日志）；
- 不使用设备指纹、不做隐蔽跨站追踪；
- 数据保留期由追踪属性配置决定，过期数据由后台任务每日清理；
- 品牌管理员可按 `visitor_id` 删除指定访客的全部追踪数据。

## 8. 排障

| 现象 | 排查方向 |
| --- | --- |
| 上报被拒绝 `DOMAIN_NOT_CONFIGURED` | 追踪属性还没配置允许域名 |
| 上报被拒绝 `DOMAIN_NOT_ALLOWED` | 站点域名（或 Origin）不在白名单 |
| `TRACKING_KEY_INVALID` | key 已轮换或复制不完整 |
| `TRACKING_DISABLED` | 追踪属性被停用 |
| 事件没出现在列表 | 事件时间超出 30 天会被截断；转化需要先在「转化目标」中配置同名事件 |
| 429 `RATE_LIMITED` | 触发属性/客户端限流，SDK 会自动重试，也可降低上报频率 |
