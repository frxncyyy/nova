> [!IMPORTANT]
> **本仓库已归档，不再维护。**
> 简体中文版已迁移到 **[YukinoWD/nova-zh-wd](https://github.com/YukinoWD/nova-zh-wd)**（`main` 分支，保留完整历史）；
> 后续更新与发布将在新仓库进行，旧 Releases 保留在本仓库。
> 本仓库的 `main` / `zh-cn` / `installer` 分支仅作历史归档保留，不再更新。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/images/logo-light.svg">
    <img alt="NOVA" src="docs/images/logo-light.svg" width="420">
  </picture>
</p>

<h3 align="center">为 Lumix GX80 / GX85 / GX7 Mark II 带来胶片观感、实时 LUT 与电影级视频</h3>

<p align="center">
  <img alt="适用机型：DMC-GX80、GX85、GX7 Mark II" src="https://img.shields.io/badge/cameras-GX80%20%7C%20GX85%20%7C%20GX7%20Mk%20II-FEB518?style=flat-square">
  <img alt="固件 1.2 与 1.3" src="https://img.shields.io/badge/firmware-1.2%20%C2%B7%201.3-555?style=flat-square">
  <img alt="状态：预发布" src="https://img.shields.io/badge/status-pre--release-orange?style=flat-square">
  <img alt="许可：MIT + Commons Clause（不可售卖）" src="https://img.shields.io/badge/licence-MIT%20%2B%20Commons%20Clause-blue?style=flat-square">
</p>

<p align="center">
  <a href="README.md">English</a> · <b>简体中文</b>
</p>

<p align="center">
  <a href="docs/zh/features.md"><b>本次更新</b></a> ·
  <a href="docs/features.md"><b>全部功能（英文）</b></a> ·
  <a href="docs/installation-first-time.md"><b>首次安装</b></a> ·
  <a href="docs/using-nova.md"><b>使用说明</b></a> ·
  <a href="docs/troubleshooting.md"><b>疑难解答</b></a>
</p>

---

> [!WARNING]
> **本版本仅供升级使用。请先用「原版安装器」安装 NOVA，再通过替换卡上的文件升级到本版本。**
> **本版本没有经过相机 v1.2 固件实测，谨慎安装！！！！！！**

---

**NOVA 是 Panasonic Lumix DMC-GX80（部分地区型号 GX85、GX7 Mark II）的免费增强固件。** 它存放在 SD 卡上：
插卡开机时，NOVA 随相机一起启动，增加新的菜单、胶片模拟、LUT 和视频模式。**把卡拔掉，相机就恢复成完全原厂的状态。**
NOVA 不会向相机内部存储器写入任何内容。

## 本次更新

这次的重点是**更快找到并留住喜欢的风格**：

- **胶片与 LUT 收藏**：在胶片架上、胶片详情页按 **Fn1** 或 **Fav** 按钮，在 LUT 行上按 **Fn1** 或色盘下方的
  **Favourite** 按钮，即可收藏。胶片会出现在胶片架最前面的 **FAV** 分栏；LUT 会出现在列表顶部的 **FAVOURITES**
  分组（带条数），并在原分组保留一份并加一条琥珀色标记。卡上的自制 LUT **按名称**记录，调整 `LUTS` 文件夹顺序或
  换卡都不会丢失。
- **一键直达胶片 / LUT 界面**：*Interface（界面）> Open Film with / Open LUT with*，可选 **Hold MENU / Hold DISP. /
  Hold Fn1**（默认 Off）。长按所设按键直接进入胶片架或 Live LUT，短按仍保留相机原本功能。**一个按键只做一件事**：
  如果把某个键分配给 *Open NOVA with*，原先占用该键的 Film / LUT 项会自动改回 *Off*，并给出提示。
- **修复主页胶片卡片穿框**：主页胶片图下方的提示文字不再穿过卡片边框。
- **修复 Live LUT 列表上下抽搐、无法划动**：列表很长时，跳到末尾或快速滑动后不再上下抖动，也不会卡住不动。

<p>
  <img src="docs/images/screens/film-favourites.png" alt="胶片架 FAV 分栏，收藏了 3 部胶片" width="49%">
  <img src="docs/images/screens/lut-favourites.png" alt="Live LUT 顶部的 FAVOURITES 分组与 Favourite 按钮" width="49%">
</p>
<p>
  <img src="docs/images/screens/interface-open-with.png" alt="Interface 页面的 Open NOVA with / Open Film with / Open LUT with" width="49%">
  <img src="docs/images/screens/home-film-card.png" alt="主页上的胶片卡片" width="49%">
</p>

## 主要功能

### 给拍照的人

- **胶片模拟**：胶片架上有 **82 款胶片**（彩色负片、反转片、黑白、电影胶片、创意）与 **14 种 Lumix 观感**，
  每一款都是真正的 3D 色彩表；可调强度、选择同一胶片的其它扫描版本，并在加载前查看色调曲线与色卡。
- **胶片收藏**：**Fn1** / **Fav** 一键收藏，占满胶片架第一栏，随时取用。
- **胶片白平衡（Film WB）**：在 LUT 之前套用该胶片特有的白平衡偏移（例如 Gold 200 的暖金色、CineStill 800T
  的冷钨丝平衡），避免自动白平衡把味道洗掉；另有手动 **WB warmth / WB tint**。
- **照片颗粒**：*胶片默认 / 关 / 低 / 标准 / 高*，可选 NOVA 的细腻胶片颗粒或相机自带的 Rough 颗粒（仅 JPEG）。
- **实时 LUT（菜单里叫 Live LUT）**：300+ 内置 LUT，另可读取卡上 `LUTS` 文件夹里的 `.cube` 文件；可选基础
  （相机风格或 V-Log L）、不透明度，并带实时预览。
- **LUT 收藏**：列表顶部 **FAVOURITES** 分组；行内 Fn1、色盘下方的 **Favourite** 按钮都可以收藏，卡上 LUT 按名称保存。
- **V-Log L**、**Cinelike D / V**、**L.Monochrome D**：相机隐藏的照片风格与真实 V-Log L 曲线。
- **色调调校与色彩混合器**：对比度、阴影、高光、中间调、黑白场与实时曲线；八个色相的饱和度与色相微调。

### 视频

- **Open gate 4:3 24p**（3328×2496，裁切 1.11）、**真 4K 24.00p** 与全画幅宽度 23.98p / 24.00p。
- **更高 4K 码率**（125 / 150 / 200 Mbps，需 V60 以上速度卡）、**隐藏的 Full HD 画质**（200 Mbps ALL-Intra 等）。
- **取消 29:59 录制限制**、**Synchro Scan** 0.1 Hz 微调、麦克风自动电平关闭、录制红框。
- **构图参考线**（2.39:1、2:1、1.85:1、16:9、4:3、1:1、4:5、9:16）与画面外压暗、安全框。

### 曝光与操作

- M 档曝光补偿、Auto ISO 上下限、最低快门速度、按测光模式分别设置曝光偏移、AF 点放大、夜间红色模式。
- **NOVA Fn**：把 32 个 NOVA 功能之一放到 Fn 按键（一键白平衡、一键照片风格、操作锁等）。

### 菜单与连接

- **NOVA 触屏菜单**：大图标、大按钮、拖动滚动、左边缘滑动返回、DISP. 半透明查看画面。
- **一键快捷键**：*Open NOVA with* / *Open Film with* / *Open LUT with*，分别把 NOVA、胶片架、Live LUT 放到
  长按的 MENU、DISP. 或 Fn1 上；短按仍是相机原本功能。
- **Lumix S9 风格菜单**：一个菜单管理全部相机设置与 NOVA，带 **My Menu**。
- **相机菜单主题**、**启动提示**（LED / 屏幕 / 两者）、**自动保存设置**、**快门计数**。
- **USB 摄像头（1080p / 30 fps）**：通过相机 USB 线输出 1920×1080 MJPEG，配套独立 **NOVA Webcam** 程序
  （Windows / macOS / Linux）。说明见 **[docs/webcam.md](docs/webcam.md)**。

更详细的功能与截图：**[docs/zh/features.md](docs/zh/features.md)**（中文）· **[docs/features.md](docs/features.md)**（英文完整版）。

## 安装与升级

> [!IMPORTANT]
> **先用原版安装器安装，再用本版本替换文件。** 本版本不提供首次安装流程，也没有在相机 v1.2 固件上实测。

1. **首次安装（只需一次）**：用 **原版 NOVA 安装器** 完成相机准备（会改写一次相机固件，约 30 分钟，需要
   USB 线、满电电池与 Panasonic 官方固件文件）。步骤见
   **[docs/installation-first-time.md](docs/installation-first-time.md)**。
2. **升级到本版本**：把本版本的 `GX80LDR.BIN`、`NOVA12.BIN`、`NOVA13.BIN` 复制到 SD 卡**根目录**，覆盖旧文件
   （`DCIM` 文件夹旁边）。设置文件 `NOVA.SAV`（旧版 `NOVA.CFG` / `NOVA.NEW` 首次读取时自动迁移）与你自己的 `LUTS` 文件夹不会被覆盖。
3. 插卡开机，出现 *"NOVA starting… ✓ NOVA ready"* 小提示即表示启动成功。

> [!TIP]
> 如果相机无法连接安装器或 NOVA Webcam，请先做一次
> **[区域解锁](docs/region-unlock.md)**，或在 **P 档** 下按住 **PLAYBACK + AF/AE LOCK + RIGHT** 开机进入临时服务模式。

## 打开 NOVA 与收藏

| 想要… | 操作 |
|---|---|
| 打开 **NOVA 菜单** | **长按 MENU/SET**（或 *Interface > Open NOVA with* 指定的 DISP. / Fn1） |
| 直接打开**胶片架** | **长按** *Interface > Open Film with* 指定的按键 |
| 直接打开 **Live LUT** | **长按** *Interface > Open LUT with* 指定的按键 |
| 打开 S9 风格菜单 | 短按 MENU/SET（*Interface > Menu style* 设为 *Lumix S9* 时） |
| 本次开机不启动 NOVA | 开机时按住 **DISP.** |
| 收藏胶片 / LUT | 胶片架或详情页按 **Fn1**（或 **Fav** 按钮）／ LUT 行按 **Fn1**（或色盘下 **Favourite**） |

## 安全与限制

- **非官方项目**：NOVA 与 Panasonic 无关，未获其认可或支持。
- **无保修**：使用风险自负，可能影响相机保修。
- **唯一有风险的时刻是首次安装**：相机要改写两次固件，期间断电可能导致无法开机；之后一切都从卡上运行。
- **NOVA 本身不写入相机**，只改内存；关机或拔电池即全部清除。
- **部分功能仍属实验性**（文档中标注），视频模式超出 Panasonic 的测试范围，请使用高速卡并在重要拍摄前检查素材。
- **本版本未在相机 v1.2 固件上实测**，请谨慎安装。

## 下载

上游原版与安装器：**[NOVA Releases（frxncyyy/nova）](https://github.com/frxncyyy/nova/releases)**。
本分支（nova-WD）的更新请从 **[本仓库的 Releases](https://github.com/YukinoWD/nova-addFavorite/releases)** 获取。

## 许可

NOVA 采用 [MIT + Commons Clause](LICENSE) 许可：可自由使用、修改与分享，**但不得售卖**。
第三方数据与字体的许可见英文 README 的 *Credits and licences* 一节。

<p align="center"><sub>NOVA 是非官方社区项目，与 Panasonic 无关，不提供任何担保。</sub></p>
