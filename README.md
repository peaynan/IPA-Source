# KSign GitHub IPA 自动软件源生成器 V1.0

一个完全运行在 GitHub Actions 上的 KSign / AltStore 软件源生成器。你只需要在
[`config/apps.json`](config/apps.json) 中维护 GitHub 仓库列表，Actions 会自动：

1. 调用 GitHub REST API 获取每个仓库的最新**正式** Release；
2. 只选择该 Release 中按 API 原始顺序出现的**第一个 `.ipa`**；
3. 下载 IPA，校验 ZIP 完整性，读取 `Payload/*.app/Info.plist`；
4. 从 IPA 提取真实版本号、Bundle ID、最低系统版本、图标；
5. 生成只包含最新有效版本的 `repo.json`；
6. 内容有变化时自动提交，GitHub Raw 地址保持不变。

**固定软件源地址（当前部署）：**

```text
https://raw.githubusercontent.com/peaynan/IPA-Source/main/repo.json
```

在 KSign 中导入这一条即可。仓库根目录的 `repo.json` 是正式发布文件，
[`public/repo.json`](public/repo.json) 是内容完全相同的镜像，方便沿用 `public/`
目录结构。

> 不使用 GitHub Pages、不使用个人服务器、不使用数据库，也不把任何 IPA 上传到本仓库。
> IPA 始终由 KSign 从原 GitHub Release 的 `browser_download_url` 下载。

---

## 目录

- [它是怎么工作的](#它是怎么工作的)
- [当前收录](#当前收录)
- [Fork 并部署](#fork-并部署)
- [添加软件](#添加软件)
- [删除或停用软件](#删除或停用软件)
- [手动更新](#手动更新)
- [查看运行日志](#查看运行日志)
- [获取固定软件源 URL](#获取固定软件源-url)
- [在 KSign 中导入](#在-ksign-中导入)
- [软件源格式](#软件源格式)
- [GitHub latest 下载别名验证](#github-latest-下载别名验证)
- [异常处理](#异常处理)
- [本地开发与测试](#本地开发与测试)
- [项目结构](#项目结构)
- [安全与限制](#安全与限制)

---

## 它是怎么工作的

```text
config/apps.json
      │
      ▼
GitHub REST API  GET /repos/{owner}/{repo}/releases/latest
      │
      ▼
按 API 顺序找到第一个 *.ipa（其余 IPA 一律忽略）
      │
      ▼
流式下载 → SHA-256 / 文件大小 / ZIP CRC 校验
      │
      ▼
Payload/<App>.app/Info.plist
  CFBundleIdentifier / DisplayName / BundleName
  CFBundleShortVersionString / CFBundleVersion
  MinimumOSVersion
      │
      ▼
IPA 图标（含 Apple CgBI PNG）→ GitHub 仓库图标 → 默认图标
      │
      ▼
与旧 repo.json 合并：成功项更新，失败项保留旧版本
      │
      ▼
重复 Bundle ID 检查 → 严格 JSON/KSign 校验 → 原子写入
      │
      ▼
无变化不提交；有变化由 Actions 提交到 main
      │
      ▼
https://raw.githubusercontent.com/<owner>/<repo>/main/repo.json
```

关键设计：

- **版本号来自 IPA**，不是 Release Tag。例如 MeloX 的 Release Tag 是 `v1.6.0`，
  但当前 IPA 内 `CFBundleShortVersionString` 是 `2.0`，源里显示的就是 `2.0`。
- **每个应用只保留一个版本**，`versions` 数组长度恒为 1，不保留历史版本。
- **失败保留旧记录**。任何单个仓库的 API、下载、解压、Info.plist、图标或校验失败，
  都不会清空软件源，也不会影响其他应用。
- **没有时间戳字段**。同样的 Release 和 IPA 会生成完全相同的字节，避免每 8 小时
  产生无意义提交。
- **下载地址使用 Release API 返回的 `browser_download_url`**，而不是猜测文件名。

---

## 当前收录

当前部署包含 10 个应用（以 `repo.json` 实时内容为准）：

| 应用 | Bundle ID | 最低系统 |
| --- | --- | --- |
| 轻哩 LiLite | `com.liuliuya.PiliNative` | iOS 17.0 |
| 知乎-- | `com.huamurui.ZhihuMinusMinus` | iOS 16.4 |
| Bangumi 番组计划 | `tv.bangumi.czy0729` | iOS 16.4 |
| EhPanda | `app.ehpanda` | iOS 27.0 |
| 哗咔漫画 HaKa Comic | `com.github.raoxwup.hakacomic` | iOS 15.0 |
| JHenTai | `top.jtmonster.jhentai` | iOS 13.0 |
| MeloX | `moye.MeloX` | iOS 26.0 |
| Simple Live | `com.xycz.simple-live` | iOS 13.0 |
| PiliNara | `com.example.pilinara` | iOS 15.0 |
| Ksign | `nya.asami.ksign` | iOS 16.0 |

这些应用都是第三方/开源项目，仅供个人学习测试。源里是**未签名 IPA**，需要你自己的
证书签名后安装；本项目不提供证书、不提供签名服务。

---

## Fork 并部署

### 1. Fork 仓库

打开 <https://github.com/peaynan/IPA-Source>，点击右上角 **Fork**，创建到你的账号。

### 2. 开启 Actions

进入你 Fork 后的仓库：

1. 打开 **Actions** 标签；
2. 如果出现 “Workflows aren’t being run on this forked repository”，点击
   **I understand my workflows, go ahead and enable them**；
3. 打开 **Settings → Actions → General**；
4. 在 **Workflow permissions** 中选择 **Read and write permissions**，保存。

工作流本身已经声明了最小权限 `permissions: contents: write`，只需要写仓库内容，
不需要 `packages`、`issues` 或 Personal Access Token。

### 3. 修改软件源地址中的用户名

Fork 后固定地址变为：

```text
https://raw.githubusercontent.com/<你的用户名>/<仓库名>/main/repo.json
```

不需要改代码：`update.yml` 会自动使用 `${{ github.repository }}` 和
`${{ github.ref_name }}` 拼出 Raw 地址。源码里的 `peaynan/IPA-Source` 只是本地
手动运行时的默认值，可被 `SOURCE_BASE_URL` 环境变量覆盖。

### 4. 首次运行

打开 **Actions → Update KSign source → Run workflow**。运行成功后：

- 根目录生成/更新 `repo.json`；
- `public/repo.json` 同步；
- `public/icons/` 生成源图标和应用图标；
- 有变化时自动产生一次 `chore(source): update ...` 提交；
- 没有变化时正常结束，不提交。

之后每 8 小时自动检查一次（UTC `17 */8 * * *`，避开最拥堵的整点，即北京时间
00:17 / 08:17 / 16:17），也可以随时
手动触发。

> GitHub 对**新建仓库**的 `schedule` 注册可能有较长延迟。若 Actions 中长时间看不到
> `schedule` 触发的运行，打开 **Actions → KSign scheduled update → Run workflow**
> 一次；该工作流会通过 `GITHUB_TOKEN` 触发 `Update KSign source`，并帮助 GitHub
> 注册定时器。之后调度器会按 UTC `17 */8` 运行；GitHub 新仓库或低流量仓库的
> `schedule` 仍可能比 8 小时更晚，需要立即更新时请手动运行。

---

## 添加软件

编辑 [`config/apps.json`](config/apps.json)，在 `apps` 数组中加入一项：

```json
{
  "name": "Example App",
  "repository": "https://github.com/owner/example",
  "enabled": true
}
```

`repository` 支持两种写法：

```json
"owner/example"
"https://github.com/owner/example"
```

也支持 `https://github.com/owner/example.git`、`git@github.com:owner/example.git`
和末尾带 `/` 的 URL。

### 必填/常用字段

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `repository` | 是 | `owner/repo` 或 GitHub 仓库 URL |
| `enabled` | 否 | 默认 `true`；`false` 时从源中移除 |
| `name` | 否 | 自定义显示名；留空时使用 IPA 的 `CFBundleDisplayName` |
| `category` | 否 | AltStore 分类，默认 `other` |
| `tintColor` | 否 | 6 位十六进制颜色，如 `3C94FC` |
| `subtitle` | 否 | 自定义一句话简介 |
| `developerName` | 否 | 自定义开发者名；默认使用仓库 owner |

**不需要也不允许**填写版本号、IPA 下载地址、Bundle ID 或 Release Tag。
版本和 Bundle ID 必须以 IPA 内的 `Info.plist` 为准。更新日志自动取自该版本
Release 的 Body，不需要在配置里填写。

保存后，`push` 修改 `config/apps.json` 会自动触发工作流。第一次添加时如果仓库
没有正式 Release、没有 IPA、IPA 无法解析，该应用会被记录为失败并跳过；已有应用
不受影响。

### 选择第一个 IPA 的规则

严格按 Release Assets 的 API 原始顺序遍历，选择**第一个**名字以 `.ipa` 结尾的
附件。即使后面还有更“合适”的 IPA，也不会尝试第二个。若需要选择特定 IPA，
请让上游仓库把目标 IPA 放在第一个，或维护一个自己的 Release。

---

## 删除或停用软件

**停用（保留配置，便于以后恢复）：**

```json
{
  "repository": "owner/example",
  "enabled": false
}
```

**彻底删除：** 从 `apps` 数组删除整个对象。

两种方式都会让该应用在下次生成时从 `repo.json` 和 `public/repo.json` 中移除。
如果只想临时隐藏、不触发上游检查，用 `enabled: false`。

---

## 手动更新

### GitHub Actions 手动执行

**Actions → Update KSign source → Run workflow → Run workflow**。

### 本地手动执行

需要 Python 3.10+：

```bash
python -m pip install -r requirements.txt
export GITHUB_TOKEN="ghp_xxx"          # 可选，但建议；未设置时只有 60 次/小时额度
export SOURCE_BASE_URL="https://raw.githubusercontent.com/<owner>/<repo>/main"
python -m scripts.main
```

Windows PowerShell：

```powershell
python -m pip install -r requirements.txt
$env:GITHUB_TOKEN = "ghp_xxx"
$env:SOURCE_BASE_URL = "https://raw.githubusercontent.com/<owner>/<repo>/main"
python -m scripts.main
```

生成后检查：

```bash
python scripts/validate_source.py repo.json public/repo.json --compare
```

如果同时改了配置和代码，建议先跑测试：

```bash
python -m unittest discover -v
```

---

## 查看运行日志

1. 打开仓库 **Actions** 标签；
2. 左侧选择 **Update KSign source**；
3. 点进某一次运行，展开 **Generate source**；
4. 每个应用都会有一行明确日志，例如：

```text
INFO example/test: release v1.2.3, first IPA Example.ipa (1234567 bytes)
INFO example/test: IPA says Example (1.2.3) minOS 16.0, sha256 ...
INFO example/test: OK v1.2.3 (icon: ipa)
ERROR example/broken: FAILED: latest release contains no .ipa asset
INFO example/broken: kept previously published v1.0.0
```

日志里**不会**输出 `GITHUB_TOKEN`。失败应用会出现在最后的 `SUMMARY` JSON 中。

---

## 获取固定软件源 URL

默认分支为 `main` 时：

```text
https://raw.githubusercontent.com/<owner>/<repo>/main/repo.json
```

默认分支为 `master` 时把 `main` 换成 `master`。

也可以使用镜像（内容相同）：

```text
https://raw.githubusercontent.com/<owner>/<repo>/main/public/repo.json
```

在浏览器直接打开该地址，应该看到 JSON，且 `apps` 数组非空。Raw 地址是固定的，
上游版本变化只改变 JSON 内容，不改变 URL。

> 国内访问 Raw 较慢时，可以在 KSign 中直接使用 `https://cdn.jsdelivr.net/gh/<owner>/<repo>@main/repo.json`，
> 或给下载地址加代理；本项目默认不依赖任何第三方镜像。

---

## 在 KSign 中导入

1. 打开 KSign；
2. 进入 **App Store / 软件源** 页面；
3. 点左上角或右上角的 **+ / 添加软件源**；
4. 粘贴固定地址：

   ```text
   https://raw.githubusercontent.com/peaynan/IPA-Source/main/repo.json
   ```

5. 保存并刷新；
6. 进入软件源，选择应用，点下载；
7. 下载完成后用你的证书签名并安装。

如果 KSign 没有显示更新日志：

- 进入应用详情页，查看 **What's New / 更新内容** 区域；KSign 1.6 读取的是
  `versions[0].localizedDescription`；
- 下拉刷新软件源；如果仍然没有，删除该源再重新添加，以清除客户端缓存；
- 用浏览器确认 Raw JSON 中该应用的 `versionDescription` 和
  `versions[0].localizedDescription` 都非空；
- KSign 的 `versionDescription` 字段也由本项目写入，以兼容读取该字段的客户端版本。

如果 KSign 提示源为空或无法解析：

- 先用浏览器确认 Raw URL 返回 JSON，而不是 404；
- 确认 JSON 的 `apps` 数组非空；
- 确认 `iconURL` 和 `downloadURL` 是可直接访问的 HTTPS 地址；
- 查看 Actions 最近一次 **Validate generated JSON** 是否通过；
- 如果刚提交，Raw CDN 可能有几十秒缓存，稍等再刷新。

设备端导入的验收清单和已知限制见 [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md)。

---

## 软件源格式

本项目以 KSign v1.6 自带的 `AltSourceKit.ASRepository` 解码器为准，同时兼容
AltStore / SideStore 的常见字段。

顶层：

```json
{
  "name": "KSign 自动软件源",
  "identifier": "com.peaynan.ksign-ipa-source",
  "subtitle": "GitHub 最新正式版 IPA · 自动聚合",
  "description": "...",
  "iconURL": "https://raw.githubusercontent.com/.../public/icons/source.png",
  "website": "https://github.com/peaynan/IPA-Source",
  "tintColor": "3C94FC",
  "apps": []
}
```

应用：

```json
{
  "name": "Example",
  "bundleIdentifier": "com.example.app",
  "developerName": "example",
  "iconURL": "https://.../public/icons/com.example.app.png",
  "subtitle": "GitHub 最新正式版 · v1.2.3",
  "localizedDescription": "Release Notes...",
  "versionDescription": "Release Notes...",
  "tintColor": "3C94FC",
  "category": "utilities",
  "versions": [
    {
      "version": "1.2.3",
      "buildVersion": "42",
      "date": "2026-01-02T03:04:05Z",
      "downloadURL": "https://github.com/.../Example.ipa",
      "size": 1234567,
      "minOSVersion": "16.0",
      "localizedDescription": "Release Notes..."
    }
  ],
  "version": "1.2.3",
  "versionDate": "2026-01-02T03:04:05Z",
  "size": 1234567,
  "downloadURL": "https://github.com/.../Example.ipa",
  "repository": "owner/example"
}
```

说明：

- `versionDate`、`version`、`size`、`downloadURL` 是 AltStore 旧读取器的兼容字段，
  与 `versions[0]` 完全一致。
- `repository` 是未知扩展字段，KSign/AltStore 解码器会忽略；它用于更新失败时把旧
  记录准确映射回配置中的仓库。
- `versions[].localizedDescription` 直接使用最新正式 Release 的 Body 作为更新日志。
- 同时写入 `versionDescription` 和应用级 `localizedDescription`，兼容 KSign / AltStore
  不同版本读取更新日志和描述字段的差异。
- Release Body 来自生成版本时已经获取的 `/releases/latest` 响应，**不会额外请求
  GitHub API**。Markdown 标题、列表、链接、代码块和正文完整保留；仅规范化换行、
  不可见控制字符和 HTML 包裹标签，不设 6000 字截断。
- Release Body 为空时写 `此版本暂无更新日志。`，不会让应用生成失败。
- `CFBundleDisplayName` 为空时回退 `CFBundleName`；两者都为空则本次更新失败。
- 重复 Bundle ID 会被检测并记录错误，后出现的应用被丢弃，不会静默覆盖。
- 每个应用只写一个 `versions` 元素，不保留历史版本。
- 图标优先从 IPA 提取（支持标准 PNG 和 Apple CgBI PNG）；失败时使用 GitHub 仓库
  owner 的头像；再失败使用内置默认图标。图标会提交到 `public/icons/`，IPA 不会。

字段的严格校验在 [`scripts/source_validator.py`](scripts/source_validator.py)，工作流
每次都会运行。

---

## GitHub latest 下载别名验证

验证地址形式：

```text
https://github.com/{owner}/{repo}/releases/latest/download/{asset_name}
```

实测（2026-12-09，详见 [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md)）：

| 场景 | 结果 |
| --- | --- |
| 文件名稳定：`Nyasami/Ksign` 的 `Ksign.ipa` | 302 → 当前 Release，Range 请求 206，可用 |
| 当前版本文件名：`LiLite-1.0.69-unsigned.ipa` | 302 → v1.0.69，Range 206，可用 |
| 旧版本文件名：`LiLite-1.0.68-unsigned.ipa` | 302 → v1.0.69 的旧文件名，随后 404 |
| GitHub 第一跳缓存 | `Cache-Control: no-cache` |
| CDN 签名资源 | 有 `Age`/`ETag`，但签名 URL 指向不可变对象，不会把旧版本当作新版本 |

结论：

- **文件名跨版本稳定**的仓库可以用 latest 别名；
- 文件名带版本号时，升级后旧别名失效；
- latest 别名只解决“下载当前文件”，不携带版本元数据，不能替代 `repo.json`；
- 本项目默认仍使用 Release API 的 `browser_download_url`，不把 latest 别名作为
  默认策略。`scripts/verify_latest.py` 可随时重新验证。

---

## 异常处理

每个应用独立处理。以下异常都会输出明确日志，并保留旧记录（如果存在）：

- 仓库不存在 / 无权限；
- GitHub API 请求失败、限流、超时、5xx；
- 没有正式 Release（只有 draft / prerelease）；
- 最新 Release 没有 `.ipa`；
- IPA 下载失败、大小不符、空文件；
- IPA 不是 ZIP、CRC 校验失败、路径穿越、加密条目；
- 缺少 `Payload/*.app/Info.plist`；
- Bundle ID 缺失/非法、版本缺失/非法、最低系统版本非法；
- 图标提取失败（自动降级，不算整体失败）；
- Bundle ID 重复。

如果所有应用都失败且没有可保留的旧记录，程序会以退出码 2 结束，**不覆盖旧
`repo.json`**。单个应用失败不会让整个 Actions 失败；只有生成/校验/写入失败才会
失败。

---

## 本地开发与测试

### 运行测试

```bash
python -m unittest discover -v
```

测试覆盖：

1. GitHub 地址解析；
2. 最新正式 Release 获取；
3. Draft / Prerelease 过滤；
4. 第一个 IPA 选择；
5. IPA 下载、大小与 SHA-256；
6. Info.plist 解析；
7. 图标提取（含 CgBI）；
8. 版本变化与无变化检测；
9. Bundle ID 重复；
10. JSON 格式 / KSign 字段校验；
11. 单个软件失败保护；
12. GitHub latest 别名验证（独立脚本）；
13. Raw URL 实际访问（部署后验证）；
14. KSign 解码器兼容（Linux Swift CI，使用 KSign v1.6 原版 `ASRepository` 模型）。

### 验证 latest 别名

```bash
python scripts/verify_latest.py \
  --case "stable=Nyasami/Ksign:Ksign.ipa" \
  --case "versioned=liuliuya2333/LiLite:LiLite-1.0.69-unsigned.ipa"
```

### KSign 解码器兼容验证

仓库包含 [`compat/`](compat/) 和 [`.github/workflows/ksign-compat.yml`](.github/workflows/ksign-compat.yml)。
工作流在 Ubuntu 24.04 + Swift 6 上：

1. 拉取 KSign v1.6 的 `AltSourceKit/Sources/AltSourceKit/Models/ASRepository.swift`；
2. 仅移除 `import SwiftUI`，用 [`compat/linux/ColorShim.swift`](compat/linux/ColorShim.swift)
   提供一个只负责 Codable 解码的 `Color` 替身；
3. 原样编译 `ASRepository`、`DateParsed`、`OSVersion` 等模型，解析已提交的
   `repo.json`；
4. 输出应用数量、Bundle ID、版本和下载地址。

**Actions → KSign decoder compatibility → Run workflow**。

最近一次成功运行：[48310429932](https://github.com/peaynan/IPA-Source/actions/runs/48310429932)，
输出 `KSign decoder OK ... apps=10`，10 个应用全部解码成功；每个应用输出
`changelog=N chars` 和 `versionDescription=N chars`，分别读取
`versions[0].localizedDescription` 与应用级 `versionDescription`，证明 KSign
可以读取更新日志。

这是 KSign **真实 Swift 解码模型**级别的验证（不是重新写一遍 JSON Schema），
但不替代 iOS 设备上的 UI 导入。设备端导入请按上面的 KSign 步骤执行。

---

## 项目结构

```text
KSign-IPA-Source/
├── .github/
│   └── workflows/
│       ├── update.yml            # 手动 / 配置变更 / 被调度器调用
│       ├── bootstrap-schedule.yml # 每 8 小时调度器（可手动运行激活）
│       └── ksign-compat.yml      # 手动/兼容代码变更，用 KSign 原版模型验证
├── config/
│   └── apps.json                 # 唯一需要维护的文件
├── scripts/
│   ├── main.py                   # 编排、失败保护、状态
│   ├── github_api.py             # 地址解析、Release API、下载
│   ├── ipa_parser.py             # IPA 完整性 / Info.plist
│   ├── icon_extractor.py         # 图标提取（CgBI）/ 回退
│   ├── source_generator.py       # 合并、生成、原子发布
│   ├── source_validator.py       # KSign/AltStore 严格校验
│   └── validate_source.py        # 校验 CLI
├── public/
│   ├── repo.json                 # 与根目录 repo.json 相同
│   ├── state.json                # Release/Asset/SHA-256 诊断信息
│   └── icons/                    # 源图标与应用图标
├── tests/
├── compat/                       # KSign 解码器兼容测试
├── requirements.txt
├── .gitignore
├── README.md
└── repo.json                     # 固定 Raw 地址使用的正式文件
```

---

## 安全与限制

- 只使用 GitHub 官方 API 和 Release 下载，不经过第三方付费服务。
- `GITHUB_TOKEN` 只用于 API 读取和提交，不写入文件、不输出到日志。
- IPA 是未签名文件，不包含在任何提交中；只提交 JSON 和图标。
- 不验证 Apple 代码签名；本项目只负责“找到并描述”IPA。
- 不保证上游 IPA 一定能被 KSign 签名/安装；证书、描述文件、设备兼容性由用户负责。
- GitHub Raw 有 CDN 缓存，提交后可能需要几十秒到几分钟才能看到新内容。
- 定时工作流目标是每 8 小时，但 GitHub 对新建/低流量仓库的 `schedule` 可能延迟
  更久；需要立即更新时请手动触发。新建仓库的 `schedule` 可能长时间未注册，可先
  运行一次 **KSign scheduled update**。
- GitHub 可能在仓库连续 60 天没有提交后暂停定时工作流。本项目遵守“无变化不产生
  无意义提交”，因此没有加心跳提交；遇到暂停时手动运行一次或做任意一次提交即可恢复。
- 当前开发/部署环境没有 iOS 设备，**KSign 设备端 UI 导入尚未执行**。已完成
  KSign v1.6 原版 Swift `ASRepository` 解码器验证，见
  [测试报告](docs/TEST_REPORT.md)；设备端步骤见上文。
- 本仓库不提供任何盗版内容，仅聚合上游公开 GitHub Release。

---

## License

代码以 MIT License 发布（见 [LICENSE](LICENSE)）。各应用、IPA、图标和 Release Notes
的版权归各自上游作者所有。
