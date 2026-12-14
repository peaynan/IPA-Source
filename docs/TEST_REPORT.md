# 测试报告

- 项目：KSign GitHub IPA 自动软件源生成器 V1.0
- 部署仓库：<https://github.com/peaynan/IPA-Source>
- 固定源：`https://raw.githubusercontent.com/peaynan/IPA-Source/main/repo.json`
- 本地环境：Windows 11、Python 3.14.5、requests 2.34.2、Pillow 12.2.0
- 测试日期：2026-12-09（Asia/Shanghai）
- 真实数据时间：2026-12-09 20:28（UTC+8）

---

## 1. 结论摘要

| 项目 | 结果 |
| --- | --- |
| 自动化单元/集成测试 | **61 项全部通过** |
| 真实 GitHub API Release 获取 | 10/10 成功 |
| 真实 IPA 下载、ZIP CRC、Info.plist 解析 | 10/10 成功 |
| 图标提取 | 9/10 从 IPA 提取；1 个回退到 GitHub 仓库图标 |
| 生成 JSON 字段校验 | 通过（根目录与 `public/` 镜像一致） |
| 更新日志 `versions[].localizedDescription` | 10/10 与 Release Body 清洗结果完全一致，Markdown 保留 |
| GitHub latest 下载别名 | 文件名稳定时可用；文件名变化后旧名 404（见第 4 节） |
| 无变化重复生成 | 第二次运行 `changed=false`，无新提交 |
| 单应用失败保护 | 通过（保留旧版本，其他应用继续） |
| KSign 真实 Swift 解码器 | **通过**：Linux Swift 6 编译 KSign v1.6 原版 `ASRepository`，解析出 10 个应用 |
| KSign 设备端 UI 导入 | **未在本环境执行**（无 iOS 设备，见第 7 节） |

---

## 2. 自动化测试

执行：

```bash
python -m unittest discover -v
```

结果：

```text
Ran 61 tests in 1.870s

OK
```

覆盖矩阵：

| 编号 | 要求 | 测试/证据 |
| --- | --- | --- |
| 1 | GitHub 地址解析 | `tests/test_github_api.py::RepositoryParsingTests`，覆盖 `owner/repo`、HTTPS、SSH、`.git`、非法主机和多余路径 |
| 2 | 最新正式 Release 获取 | `LatestReleaseTests`，校验 `/releases/latest` 路径、Token 头和返回字段 |
| 3 | Draft / Prerelease 过滤 | 两个独立测试，模拟远端返回 draft/prerelease，必须抛出 `NoStableRelease` |
| 4 | 第一个 IPA 选择 | `select_first_ipa` 测试：文本、第一个 IPA、第二个 IPA，必须选第一个 |
| 5 | IPA 下载 | 流式下载、大小校验、SHA-256、失败清理 `.part` |
| 6 | Info.plist 解析 | 有效/缺失/损坏 ZIP、Bundle ID、版本、构建号、显示名、MinimumOSVersion |
| 7 | 图标提取 | 标准 PNG、Apple CgBI PNG、2x2 像素解码、无图标回退、仓库图标下载失败 |
| 8 | 版本变化检测 | `test_success_updates_and_no_change_second_run`；第二轮 `changed=false` |
| 9 | Bundle ID 重复 | 集成测试：同 Bundle 两个仓库只保留第一个，Summary 记录 duplicate，不静默覆盖 |
| 10 | JSON 格式 | `source_validator` 严格校验 + 已提交 `repo.json` 校验 + 镜像字节一致 |
| 11 | 单应用失败保护 | API 失败时保留旧 `0.9.0` 版本；另一个应用仍正常更新 |
| 12 | latest 下载别名 | `scripts/verify_latest.py` 真实网络测试（第 4 节） |
| 13 | Raw URL 实际访问 | 部署后请求（第 5 节） |
| 14 | KSign 兼容 | 严格 schema + KSign v1.6 `ASRepository` 原版模型解码 CI（第 6 节） |
| 15 | 更新日志 | Release Body 写入 `versions[].localizedDescription`；空 Body 默认文本；长 Markdown 不截断；无第二次 API 请求 |

本地生成两次的输出：

```text
第一次: changed=true  (首次写入 repo.json / public/repo.json)
第二次: changed=false (无任何文件变化)
```

---

## 3. 真实 IPA 解析结果

2026-12-09 对 10 个配置仓库执行真实的 Release API + IPA 下载 + 解析。

| 应用 | Bundle ID | IPA 版本 | Build | minOS | 大小 (bytes) | SHA-256（前 16 位） | 图标 |
| --- | --- | --- | --- | --- | ---: | --- | --- |
| 轻哩 LiLite | `com.liuliuya.PiliNative` | 1.0.69 | 94 | 17.0 | 37,302,136 | `e8014da1d02f3673` | IPA |
| 知乎-- | `com.huamurui.ZhihuMinusMinus` | 0.10.1 | 1 | 16.4 | 14,916,202 | `a5f8a78eeb5a4ebe` | IPA |
| Bangumi 番组计划 | `tv.bangumi.czy0729` | 8.42.4 | 1 | 16.4 | 30,154,735 | `86cf59dcc8d82f3c` | IPA |
| EhPanda | `app.ehpanda` | 3.1.0 | 170 | 27.0 | 21,045,449 | `5fac78fcb991b0f3` | IPA |
| 哗咔漫画 HaKa Comic | `com.github.raoxwup.hakacomic` | 1.2.9 | 1 | 15.0 | 12,838,828 | `08a72187d8012f98` | GitHub 仓库（IPA 内仅 Assets.car） |
| JHenTai | `top.jtmonster.jhentai` | 8.0.18 | 344 | 13.0 | 13,027,008 | `9da792f811e7a201` | IPA |
| MeloX | `moye.MeloX` | **2.0** | 9110600 | 26.0 | 29,832,862 | `cb554b1d13b1c0b3` | IPA |
| Simple Live | `com.xycz.simple-live` | 1.13.4 | 11304 | 13.0 | 31,996,317 | `3845b1a451e8f240` | IPA |
| PiliNara | `com.example.pilinara` | 2.2.1 | 6286 | 15.0 | 26,751,816 | `1f237392d987d599` | IPA |
| Ksign | `nya.asami.ksign` | 1.6 | 1 | 16.0 | 16,394,645 | `57fbab135bdcd584` | IPA |

重要观察：

- **MeloX 的 Release Tag 是 `v1.6.0`，但 IPA 内版本是 `2.0`**。这验证了“版本以
  Info.plist 为准，不把 Tag 当版本”的设计。
- EhPanda 最新 Release 中有 9 个 IPA；按 API 顺序选择了第一个
  `EhPanda-AltStore.ipa`，没有尝试其他 IPA。
- 9 个应用的图标来自 IPA；其中多数是 Apple CgBI PNG，普通 Pillow 无法读取，
  实现中加入了 CgBI 解码（raw deflate + BGRA + 预乘 alpha）。
- HaKa Comic 的 IPA 只有 `Assets.car`，没有可直接读取的 PNG，按降级链使用
  GitHub 仓库 owner 头像；不会因此让整个应用更新失败。

### 3.1 更新日志字段验证

对 `repo.json` 的每个 `versions[0].localizedDescription`、应用级
`versionDescription` 与当前 GitHub Release Body 重新清洗后的结果逐字比较
（2026-12-09 21:15 UTC+8）：

| 应用 | Release Body 字符数 | JSON 更新日志字符数 | 完全一致 | Markdown |
| --- | ---: | ---: | --- | --- |
| 轻哩 LiLite | 1,355 | 1,354 | 是 | 标题/列表 |
| 知乎-- | 1,202 | 1,185 | 是 | 标题/列表/链接 |
| Bangumi 番组计划 | 440 | 425 | 是 | 链接/列表 |
| EhPanda | 5,359 | 5,153 | 是 | 标题/列表 |
| 哗咔漫画 HaKa Comic | 69 | 69 | 是 | 列表 |
| JHenTai | 116 | 112 | 是 | 列表 |
| MeloX | 4,449 | 4,448 | 是 | 标题/列表 |
| Simple Live | 3,921 | 3,810 | 是 | 标题/列表 |
| PiliNara | 3,099 | 3,098 | 是 | 标题/列表 |
| Ksign | 1,688 | 1,664 | 是 | 正文/段落 |

字符数差异来自换行规范化、HTML 包裹标签（如 `<details>`）和不可见字符清理，
正文内容没有被截断。JSON 中仍保留 Markdown 标题、列表、链接和代码块。
`versionDescription` 与 `versions[0].localizedDescription` 内容完全一致；KSign 的
`ASRepository.App` 模型同时提供这两个字段，避免不同版本只读取其中一个。

空 Body 的默认值为 `此版本暂无更新日志。`，由单元测试
`test_empty_release_notes_have_default` 覆盖，应用仍会正常进入软件源。

---

## 4. GitHub latest 下载别名验证

测试地址：

```text
https://github.com/{owner}/{repo}/releases/latest/download/{asset_name}
```

使用 `scripts/verify_latest.py`，不使用 GitHub API：

| 场景 | 第一跳 | 读取结果 | 结论 |
| --- | --- | --- | --- |
| `Nyasami/Ksign` / `Ksign.ipa`（文件名稳定） | 302 → `.../download/v1.6/Ksign.ipa` | HTTP 206，`Content-Range: bytes 0-0/16394645`，首字节 `50`（`P`，ZIP） | 可用 |
| `liuliuya2333/LiLite` / `LiLite-1.0.69-unsigned.ipa`（当前版本名） | 302 → `.../download/v1.0.69/LiLite-1.0.69-unsigned.ipa` | HTTP 206，`Content-Range: bytes 0-0/37302136` | 可用 |
| 同上 / `LiLite-1.0.68-unsigned.ipa`（旧版本名） | 302 → `.../download/v1.0.69/LiLite-1.0.68-unsigned.ipa` | HTTP 404，`Not Found` | 失败 |

缓存观察：

- GitHub 第一跳：`Cache-Control: no-cache`。
- 最终 `release-assets.githubusercontent.com` 签名 URL：有 `Age`（本次约 2890 秒）
  和 `ETag`，但签名 URL 指向不可变对象。
- 未观察到“latest 别名返回旧版本内容”的缓存问题；但文件名变化导致的 404 是确定
  存在的。

结论：

1. 文件名跨版本一致的仓库，latest 别名可作为可选下载地址。
2. 文件名带版本号时，新版本发布后旧别名会 404。
3. latest 别名不提供版本号、日期、大小等元数据，不能作为完整软件源。
4. 默认仍使用 `browser_download_url`，`repo.json` 才负责版本元数据。

---

## 5. Raw URL 与部署验证

部署仓库：<https://github.com/peaynan/IPA-Source>

固定地址：

```text
https://raw.githubusercontent.com/peaynan/IPA-Source/main/repo.json
```

验证项：

- [x] HTTP 200
- [x] `Content-Type: text/plain; charset=utf-8`（Raw 正常行为，KSign 按字节解析 JSON）
- [x] JSON 可解析
- [x] `apps` 数量为 10
- [x] 根目录与 `public/repo.json` 字节一致
- [x] 每个 `iconURL` 返回 200 且为 `image/png`
- [x] 每个 `downloadURL` 返回 200 且为 `application/octet-stream`
- [x] GitHub Actions 首次运行通过
- [x] 第二次运行 `changed=false`，提交步骤输出 “No content changes; nothing to commit.”

### 部署记录

| 项目 | 结果 |
| --- | --- |
| 仓库 | <https://github.com/peaynan/IPA-Source> |
| 固定源 | <https://raw.githubusercontent.com/peaynan/IPA-Source/main/repo.json> |
| Raw HTTP | 200，134,635 bytes，`ETag: W/"da573ea696de5e65a3739adbc8c85569aaad44e4445381d98a381975b861b75d"` |
| 根/镜像 SHA-256 前缀 | `530139823aa6f281`（两者相同） |
| 首次 Actions 运行 | [48302219443](https://github.com/peaynan/IPA-Source/actions/runs/48302219443) — success |
| 无变化 Actions 运行 | [48304294674](https://github.com/peaynan/IPA-Source/actions/runs/48304294674) — success，`changed=false` |
| 最终代码后运行 | [48305670235](https://github.com/peaynan/IPA-Source/actions/runs/48305670235) — success，`changed=false` |
| 更新日志功能运行 | [48308737274](https://github.com/peaynan/IPA-Source/actions/runs/48308737274) — success，`changed=false` |
| `versionDescription` 功能运行 | [48310430017](https://github.com/peaynan/IPA-Source/actions/runs/48310430017) — success，`changed=false` |
| KSign 解码器运行 | [48305123370](https://github.com/peaynan/IPA-Source/actions/runs/48305123370) — success |
| KSign 更新日志解码 | [48310429932](https://github.com/peaynan/IPA-Source/actions/runs/48310429932) — success，10/10 应用 `changelog` 与 `versionDescription` 均非空 |
| 源图标 | 200，`image/png`，7,707 bytes |
| 10 个应用图标 | 全部 200，`image/png` |
| 10 个 IPA 下载地址 | 全部 200，`application/octet-stream`，大小与 JSON 一致 |

Raw 地址带 `Cache-Control: max-age=300`；刚提交后最多约 5 分钟 CDN 延迟属于正常现象。

---

## 6. KSign 兼容性

### 6.1 字段校验

`scripts/source_validator.py` 以 KSign v1.6 的
`AltSourceKit/Sources/AltSourceKit/Models/ASRepository.swift` 为参考：

- `apps` 必须为非空数组（KSign 解码器对空源直接抛错）；
- 每个 `Version` 必须有字符串 `version`；
- `date` 支持 ISO-8601 / `Z`；
- `size` 为整数；
- `minOSVersion` 为字符串；
- `iconURL` / `downloadURL` 为合法 URL；
- `Color` 为 6 位十六进制；
- 未知字段（如 `repository`）被忽略，不破坏解码。

生成的 `repo.json` 已通过该严格校验。

### 6.2 KSign 原版解码器

最初尝试了 `macos-latest` runner，但该 runner 在本次会话期间长时间排队（超过 20 分钟），
因此最终使用更稳定的 Ubuntu + Swift 方案：

`.github/workflows/ksign-compat.yml` 会：

1. 在 Ubuntu 24.04 安装 Swift 6.0；
2. 从 KSign `v1.6` 拉取**原版**
   `AltSourceKit/Sources/AltSourceKit/Models/ASRepository.swift`；
3. 仅移除 `import SwiftUI`，用 `compat/linux/ColorShim.swift` 提供只负责 Codable
   解码的 `Color` 替身；
4. 原样编译 `ASRepository`、`DateParsed`、`OSVersion`、`App`、`Version` 等模型；
5. 用 `JSONDecoder` 解析仓库中的 `repo.json`，输出每个应用的名称、Bundle ID、
   版本、下载地址。

运行结果（[48305123370](https://github.com/peaynan/IPA-Source/actions/runs/48305123370)）：

```text
KSign decoder OK
source=... id=com.peaynan.ksign-ipa-source apps=10
- LiLite | com.liuliuya.PiliNative | v1.0.69 | changelog=1354 | versionDescription=1354 | https://github.com/...
- 知乎-- | com.huamurui.ZhihuMinusMinus | v0.10.1 | changelog=1185 | versionDescription=1185 | https://github.com/...
- Bangumi 番组计划 | tv.bangumi.czy0729 | v8.42.4 | changelog=425 | versionDescription=425 | https://github.com/...
- EhPanda | app.ehpanda | v3.1.0 | changelog=5153 | versionDescription=5153 | https://github.com/...
- HaKa Comic | com.github.raoxwup.hakacomic | v1.2.9 | changelog=69 | versionDescription=69 | https://github.com/...
- JHenTai | top.jtmonster.jhentai | v8.0.18 | changelog=112 | versionDescription=112 | https://github.com/...
- MeloX | moye.MeloX | v2.0 | changelog=4448 | versionDescription=4448 | https://github.com/...
- Simple Live | com.xycz.simple-live | v1.13.4 | changelog=3810 | versionDescription=3810 | https://github.com/...
- PiliNara | com.example.pilinara | v2.2.1 | changelog=3098 | versionDescription=3098 | https://github.com/...
- Ksign | nya.asami.ksign | v1.6 | changelog=1664 | versionDescription=1664 | https://github.com/...
```

（Actions 日志中的中文显示为终端 locale 导致的乱码，JSON 本身是 UTF-8，解码成功。）

`changelog=N chars` 来自 KSign 的 `App.Version.localizedDescription`，对应
`repo.json` 的 `versions[0].localizedDescription`。10 个应用均非空，最短 69 字符、
最长 5153 字符，说明 KSign 的解码模型能正常读取并展示更新日志。

这一验证使用的是 KSign 的真实 model，而不是另写一个宽松的 JSON 检查器；但它仍然
不是 KSign iOS App 的完整 UI 流程。

### 6.3 设备端导入

当前开发环境是 Windows，没有 iOS/iPadOS 设备或可运行 KSign 的模拟器，因此
**没有伪造“已在 KSign 中实际导入”的结论**。设备端验收请按下面步骤执行：

1. KSign 中打开软件源页面，添加固定 Raw 地址；
2. 确认显示 10 个应用和图标；
3. 下载任意 IPA（建议 Ksign 自身，文件名稳定）；
4. 使用自己的证书签名并安装；
5. 在 KSign 中下拉刷新，确认版本号和 Release Notes 更新。

如果设备端导入失败，请提供 KSign 版本和错误提示，再根据日志修正。解析器级
（KSign v1.6 原版 Swift 解码器）验证和 HTTP 下载验证已经覆盖 JSON 结构与
下载地址两大部分。

---

## 7. 定时调度诊断（2026-12-10）

检查 GitHub Actions 运行历史：

- 14 次运行全部是 `push` 事件，`schedule` 事件为 **0**；
- `Update KSign source` 工作流状态为 `active`，默认分支为 `main`；
- cron 从 `*/30` 改为避开整点的 `23,53`，仍无 `schedule`；临时 5 分钟调度、
  纯 `schedule` 探针也没有触发；
- 通过 `GITHUB_TOKEN` 成功触发 `workflow_dispatch`，证明工作流本身和权限正常。

结论：这是 GitHub 对**新建仓库**的 `schedule` 注册/派发延迟，不是 YAML 或业务代码
错误。已做两项兼容措施：

1. 将调度独立到 `KSign scheduled update`（`bootstrap-schedule.yml`），避免编辑
   主工作流导致 schedule 注册失效；
2. 提供 `workflow_dispatch` 手动激活入口。用户在 Actions 页面运行一次
   **KSign scheduled update**，即可立即触发一次更新，并帮助 GitHub 注册定时器。

### 2026-12-15 实测与调整

调度器注册后，2026-12-10 至 2026-12-14 实际只收到 **7 次** `schedule` 事件
（平均约 15 小时一次），说明 GitHub 对新仓库的调度限流长期存在，而不是只延迟
注册。期间 `Update KSign source` 全部成功，但 LiLite v1.0.77 发布后源仍停留在
v1.0.76，直到手动刷新才更新。

按用户要求，调度周期改为 **每 8 小时**：

```yaml
- cron: "17 */8 * * *"   # UTC 00:17 / 08:17 / 16:17
```

即北京时间约 00:17 / 08:17 / 16:17。GitHub 仍可能把实际触发时间推迟到 8 小时
以后；需要立即更新时手动运行 `Update KSign source` 或 `KSign scheduled update`。
这不影响软件源内容和更新日志。

---

## 8. 已知限制

- 不验证 Apple 代码签名；只分发未签名 IPA。
- 不解析 `Assets.car`，只支持 IPA 内可直接读取的 PNG（含 CgBI）；否则回退。
- 不保留历史版本；`versions` 恒为一个元素。
- 只支持正式 Release；Draft / Prerelease 不处理。
- 只选第一个 IPA，不按架构、文件名或大小挑选。
- 每个应用更新都要下载并解析完整 IPA，10 个应用约 250 MB/次；这是“以 IPA 为准”
  的代价。GitHub Actions 公共仓库免费额度足够，私有仓库需注意额度。
- 定时任务可能被 GitHub 延迟，手动触发可立即运行。
- GitHub 可能在仓库连续 60 天无提交后暂停定时工作流；手动运行一次可恢复。为遵守
  “无变化不提交”，没有加入心跳提交。
- Raw CDN 有缓存，提交后不一定立即在所有节点可见。
- 设备端 KSign UI 导入仍需人工验收（本环境无法执行）。
