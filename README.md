# rule-set

个人自用的 mihomo (Clash.Meta) 分流规则集。每天自动从多个上游公开规则仓库抓取、合并、去重、按优先级相减后发布到 `ruleset` 分支，`main` 分支只放生成脚本和来源定义。

设计目标：

- 国内流量直连（`DIRECT`），direct 覆盖尽量全；
- AI 服务单独走 `AI` 策略组；
- 其余需要代理的流量走 `节点操作` 策略组；
- 不包含任何去广告 / 拦截（REJECT）规则；
- 不增加策略组，配置侧只需要引用下面几个 rule-provider。

## 产物（ruleset 分支）

| 文件 | behavior | 用途 | 建议策略 |
| --- | --- | --- | --- |
| `meta/domain/private.list` | domain | 私有/局域网域名 | DIRECT |
| `meta/domain/ai.list` | domain | AI 服务 | AI |
| `meta/domain/direct-cn.list` / `.mrs` | domain | 国内直连全集 | DIRECT |
| `meta/domain/proxy.list` | domain | 已知国外服务 | 节点操作 |
| `meta/domain/geolocation-not-cn.list` | domain | 国外站点兜底（含 GFWList、非 CN 顶级域名） | 节点操作 |
| `meta/domain/fake-ip-filter.list` | domain | fake-ip 白名单（NTP/STUN/联机等需真实 IP） | DNS fake-ip-filter |
| `meta/ipcidr/private.list` | ipcidr | 私有网段 | DIRECT |
| `meta/ipcidr/cn.list` | ipcidr | 国内 IP 段 | DIRECT |
| `meta/ipcidr/proxy.list` | ipcidr | Google/Telegram/Netflix 等服务 IP 段 | 节点操作 |
| `meta/classical/asn-china.list` | classical | 国内 ASN（IP-ASN，需 ASN 数据库） | DIRECT |

每个 domain/ipcidr 文件都有同名 `.mrs` 二进制版，条目与 `.list` 完全一致。

引用地址（任选其一，国内网络优先 kkgithub 镜像）：

```text
https://raw.kkgithub.com/55gY/rule-set/ruleset/meta/domain/ai.list
https://raw.githubusercontent.com/55gY/rule-set/ruleset/meta/domain/ai.list
https://cdn.jsdelivr.net/gh/55gY/rule-set@ruleset/meta/domain/ai.list
```

## 推荐规则顺序

```yaml
rules:
  - RULE-SET,private,DIRECT
  - RULE-SET,private-ip,DIRECT,no-resolve
  - RULE-SET,ai,AI
  - RULE-SET,direct-cn,DIRECT
  - RULE-SET,proxy,节点操作
  - RULE-SET,geolocation-not-cn,节点操作
  - RULE-SET,proxy-ip,节点操作,no-resolve
  - RULE-SET,cn-ip,DIRECT,no-resolve
  - RULE-SET,asn-china,DIRECT,no-resolve
  - MATCH,漏网之鱼
```

生成时已按 `private > ai > direct-cn > proxy > geolocation-not-cn` 做集合相减：ai 覆盖的条目从低优先级集剔除；direct-cn 中被 proxy 后缀覆盖的后缀条目剔除，但精确域名保留（例如 `fonts.googleapis.com` 这类国内可达端点靠顺序直连）；Gitee 等国内服务不会被 gits 类聚合集带去代理。

ASN 规则需要 mihomo 能查 ASN 数据库，配置里加：

```yaml
geo-auto-update: true
geo-update-interval: 24
geox-url:
  asn: "https://github.com/MetaCubeX/meta-rules-dat/releases/download/latest/GeoLite2-ASN.mmdb"
```

（ASN 数据库来自 MetaCubeX/meta-rules-dat 的 latest 发布；直连 github.com 不通时可换你常用的 GitHub 镜像前缀。）

## 来源引用

本仓库的规则数据全部来自下列上游公开仓库，经合并、去重、格式转换和优先级相减后重新发布。感谢各位作者的维护。

| 上游仓库 | 许可证 | 取用内容 |
| --- | --- | --- |
| [MetaCubeX/meta-rules-dat](https://github.com/MetaCubeX/meta-rules-dat) | GPL-3.0 | geosite/geoip 分类（cn、geolocation、ai、google、telegram 等） |
| [Loyalsoldier/clash-rules](https://github.com/Loyalsoldier/clash-rules) | GPL-3.0 | direct 全集、apple、icloud、google、proxy、gfw、tld-not-cn、cncidr、telegramcidr |
| [QuixoticHeart/rule-set](https://github.com/QuixoticHeart/rule-set) | GPL-3.0 | ai、cn、apple-cn、microsoft-cn、games-cn、cdn、socialmedia、流媒体、crypto、forum、ecommerce、fake-ip-filter 及 IP 集 |
| [VPSDance/ai-proxy-rules](https://github.com/VPSDance/ai-proxy-rules) | MIT | 全球 AI 服务商聚合、国内 AI 服务商 |
| [SukkaW/Surge](https://github.com/SukkaW/Surge) | AGPL-3.0 | cdn/download/game-download、domestic、apple_cn、global、telegram、microsoft、ai、国内补充 CIDR |
| [Aethersailor/Custom_OpenClash_Rules](https://github.com/Aethersailor/Custom_OpenClash_Rules) | CC-BY-SA-4.0 | Custom_Direct、Steam_CDN、Game_Download_CDN、IPTV、Custom_Proxy 及 IP 集 |
| [blackmatrix7/ios_rule_script](https://github.com/blackmatrix7/ios_rule_script) | GPL-2.0 | ChinaMax、Global、Proxy、ChinaIPs |
| [ACL4SSR/ACL4SSR](https://github.com/ACL4SSR/ACL4SSR) | CC-BY-SA-4.0 | ChinaDomain、GoogleCN、SteamCN、PublicDirectCDN、ProxyMedia、ProxyGFWlist、中国云厂商 IP |
| [DustinWin/ruleset_geodata](https://github.com/DustinWin/ruleset_geodata) | GPL-3.0 | fakeip-filter、applications、cn/proxy/media 等 mihomo 规则集 |
| [felixonmars/dnsmasq-china-list](https://github.com/felixonmars/dnsmasq-china-list) | WTFPL | accelerated-domains.china、apple.china、google.china |
| [Accademia/Additional_Rule_For_Clash](https://github.com/Accademia/Additional_Rule_For_Clash) | MIT | Gemini、Grok、Copilot、AppleAI 补充域名 |
| [VirgilClyne/GetSomeFries](https://github.com/VirgilClyne/GetSomeFries) | GPL-3.0 | ASN.China |
| [Kwisma/ASN-List](https://github.com/Kwisma/ASN-List) | GPL-3.0 | CN ASN 列表 |
| [HotKids/Rules](https://github.com/HotKids/Rules) | 未声明 | GenAI、Finance、Crypto、Streaming 等分类 |
| [kenzok8/ruleset](https://github.com/kenzok8/ruleset) | 未声明 | AI/Claude 补充、Direct 补充、FakeIPFilter、ApplePush |
| [Giveupmoon/Clash_Rules_Yaml](https://github.com/Giveupmoon/Clash_Rules_Yaml) | 未声明 | Giveup_Proxy |
| [LM-Firefly/Rules](https://github.com/LM-Firefly/Rules) | 未声明 | Domestic、CCC-CN、GlobalMedia、PROXY、CN-IP |

未声明许可证的上游仅作规则数据引用并在此注明来源；如原作者希望移除，请提 issue。

## 生成与更新

- `sources.yaml`：上游来源与目标集映射；
- `custom/additions.yaml` / `custom/exclusions.yaml`：手工补充与排除；
- `scripts/build.py`：抓取、解析（domain/classical/YAML payload/dnsmasq 多种格式）、合并、相减、校验条目数下限、输出 `.list` 并用 mihomo 转 `.mrs`；
- GitHub Actions 每天北京时间 09:00 自动生成并以单提交强推 `ruleset` 分支；任一上游抓取失败或条目数异常时整轮中止，保留上一版产物。

本地生成：

```bash
pip install pyyaml
python3 scripts/build.py --out dist
```

## 许可证

本仓库以 AGPL-3.0 发布（见 LICENSE）。上游数据各自遵循其原许可证，见上表。
