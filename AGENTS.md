# AGENTS.md

个人 mihomo 分流规则集生成仓。`main` 放脚本与来源定义，产物发布到 `ruleset` 分支（单提交强推，不留历史）。

## 铁律

- 不加去广告/拦截（REJECT）规则；策略只有 DIRECT、AI、节点操作、漏网之鱼。
- direct 要全量覆盖：新来源优先并入 direct-cn，而不是只取子集。
- 个人自定义域名/IP 不进本仓（公开仓），只留在用户本地 Clash 配置。
- 新增/更换上游来源必须同步更新 README 来源引用表；无许可证仓库也可引用，但必须在 README 注明。
- 任一上游抓取失败或条目数低于下限，整轮生成中止，不发布半成品。
- 优先级相减顺序固定：private > ai > direct-cn > proxy > geolocation-not-cn；direct 精确域名在 proxy 后缀下保留（国内可达端点例外），direct 后缀被 proxy 后缀覆盖则剔除。
- 改生成逻辑后先本地跑 `python3 scripts/build.py --out dist` 并核对条目数与样本分流，再推送。
