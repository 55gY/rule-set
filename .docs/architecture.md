# 架构

## 数据流

上游公开仓库（raw 文件 / release 资产）→ `scripts/build.py` 抓取 → 多格式解析（mihomo domain-set、classical、YAML payload、dnsmasq server=、Surge domainset）→ 按目标集并集 → 手工补充/排除 → 优先级相减 → 条目数下限校验 → 输出 `.list`，mihomo `convert-ruleset` 转 `.mrs` → GitHub Actions 单提交强推 `ruleset` 分支 → 客户端 rule-provider 每日拉取（kkgithub 镜像优先）。

## 目标集与优先级

private > ai > direct-cn > proxy > geolocation-not-cn，IP 集 proxy-ip > cn-ip > asn-china（均 no-resolve）。相减规则见 AGENTS.md。

## 失败策略

任一上游抓取失败（重试 3 次后）或任一产物条目数低于 `MIN_COUNTS`，整轮中止、不发布，客户端继续用上一版。
