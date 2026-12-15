# NOVA 功能详解（中文）

[首页](../../README.zh-CN.md) · [英文完整版](../features.md) · [首次安装](../installation-first-time.md) · [使用说明](../using-nova.md) · [疑难解答](../troubleshooting.md)

截图全部来自 NOVA 的 PC 模拟器，运行的是与相机相同的菜单代码。

> [!WARNING]
> **本版本仅供升级。** 请先用**原版安装器**安装 NOVA，再用本版本替换卡上的文件。
> **本版本没有经过相机 v1.2 固件实测，谨慎安装！！！！！！**

---

## 本次更新

### 胶片与 LUT 收藏

- **胶片**：在胶片架上、胶片详情页按 **Fn1**，或点详情页的 **Fav** 按钮，胶片就会出现在胶片架最前面的 **FAV**
  分栏（位于 *Colour / Slide / B&W / Cine / Lumix / Creative* 之前）。再次按下即取消收藏，**Fav** 按钮会从描边
  变为实心琥珀色。强度、同款胶片的其它扫描版本、Film WB 在收藏栏里同样可用。
- **LUT**：在 LUT 行按 **Fn1**、点色盘下方的 **Favourite** 按钮，或触摸该按钮，LUT 会被加入列表顶部的
  **FAVOURITES** 分组（标题带条数），同时在 *Built-in* / *On the card* 原分组保留一份，行名前多一条琥珀色竖条。
  卡上的自制 LUT **按名称**记录（最多 16 个），因此调整 `LUTS` 文件夹顺序或换卡都不会丢失；当前卡上不存在的名称
  不计入收藏数，也不会显示。
- **收藏/取消收藏时列表不跳转**：光标停在原来那一行，不会跳到顶部的 FAVOURITES 分组，也不会被拉回原分组。

<p>
  <img src="../images/screens/film-favourites.png" alt="胶片架 FAV 分栏" width="49%">
  <img src="../images/screens/film-detail-fav.png" alt="胶片详情页，Fav 按钮已点亮" width="49%">
</p>
<p>
  <img src="../images/screens/lut-favourites.png" alt="Live LUT 的 FAVOURITES 分组与 Favourite 按钮" width="49%">
</p>

### 一键直达胶片 / LUT 界面

在 *Interface（界面）* 页面新增两行：

- **Open Film with**：长按所设按键直接进入**胶片架**。
- **Open LUT with**：长按所设按键直接进入 **Live LUT**。

两项都可选 **Off / Hold MENU / Hold DISP. / Hold Fn1**，默认 **Off**；**短按**仍然执行相机原本的功能（例如
MENU、DISP.、Fn1 的原功能）。原来的 **Open NOVA with** 没有 *Off* 项——NOVA 总得有一个键可以打开。

**一个按键只做一件事。** 如果把某个键分配给 *Open Film with*，而该键已被 *Open NOVA with* 占用，则不允许选择；
反过来把 *Open NOVA with* 改到 Film / LUT 正在使用的键时，NOVA 会把对应项自动改回 *Off*，并提示
"Open Film with is now Off" 之类的信息。

<p>
  <img src="../images/screens/interface-open-with.png" alt="Interface 页面的三行快捷键设置" width="49%">
  <img src="../images/screens/home-film-card.png" alt="主页胶片卡（提示文字不再穿框）" width="49%">
</p>

### 修复

- **主页胶片卡穿框**：加载胶片后，主页胶片图下方的说明文字不再穿过卡片边框，卡片内部按钮位置不变。
- **Live LUT 列表上下抽搐、划不动**：列表很长时（例如几百条 LUT），直接跳到末尾或快速甩动后，滚动弹簧在跨度大时
  溢出，停在错误的位置并来回抖动，看起来像"卡住划不动"。现在滚动量做了限幅，落点准确，随时可以继续拖动。

## 胶片模拟

从主页打开胶片架，像在架子上挑胶卷一样浏览：**Colour / Slide / B&W / Cine / Lumix / Creative** 六个分栏，
共 **82 款胶片** 与 **14 种 Lumix 观感**。每款胶片都是真实的 3D 色彩表，由相机的色彩硬件套用在中性底片上。

详情页显示该胶片的**色调曲线**（与相机自身对比）和由胶片数据计算出的 **24 色色卡**。**Fine-tune** 可调
**强度**（0 = 原相机，100 = 完整胶片）、选择同款胶片的**其它扫描版本**，以及 **Film WB**（按胶片特性做白平衡
偏移）与手动 **WB warmth / WB tint**。

少数胶片没有可自由使用的公开数据，是 NOVA 自己的配方，在架上标为 **"recipe"**。

## 实时 LUT（Live LUT）

类似新型号 Lumix 的实时 LUT：

- **300+ 内置 LUT**（胶片、观感、伪色），另有两款内置 V-Log LUT。
- **自制 LUT**：卡上 `LUTS` 文件夹里的标准 `.cube` 文件（2–65 点）。
- **基础**：*相机风格*（套在照片风格或胶片之上）或 *V-Log L*。
- **不透明度** 0–100%，以及整条链路的色卡预览。
- **收藏**：见上文；收藏项在顶部 FAVOURITES 分组，与原分组并存。

**添加自制 LUT**

1. 在卡根目录建立 `LUTS` 文件夹。
2. 把 `.cube` 文件复制进去，改成**短文件名**：不超过 8 个字符，扩展名 **`.CUB`**。
   例如 `Kodak 2383 Print.cube` → `K2383.CUB`。
3. 打开 *Live LUT*，文件会列在 **On the card** 分组下。

NOVA 不会修改或删除这个文件夹里的文件。

## Interface（界面）设置

- **Language**：*Auto* 跟随相机语言。
- **Menu style**：NOVA 或 Lumix S9；S9 引导线；S9 选择颜色。
- **Accent colour**：Lumix 黄、Leica 红、青、单色。
- **Open NOVA with / Open Film with / Open LUT with**：见上文"一键直达"。
- **Status chip in live view**、**Start-up indicator**、**Touch control**。
- **Camera menu theme**：把相机自身菜单改成新型号 Lumix 的外观。

## 视频、曝光与其它

- **Open gate 4:3 24p**、真 4K 24.00p、全宽 23.98p / 24.00p；4K 码率 125 / 150 / 200 Mbps；隐藏的 FHD 200 Mbps
  ALL-Intra 等；取消 29:59 限制；Synchro Scan；麦克风自动电平关闭；录制红框；构图参考线。
- **曝光**：M 档曝光补偿、Auto ISO 上下限、最低快门速度、测光模式曝光偏移、AF 点放大、夜间红色模式。
- **NOVA Fn**：32 个 NOVA 功能放到 Fn 按键。
- **Lumix S9 风格菜单**：一个菜单管理全部 145 项相机设置与 NOVA，带 **My Menu**。
- **USB 摄像头**：1080p / 30 fps，配套 **NOVA Webcam** 程序（[说明](../webcam.md)）。

英文完整文档（含全部功能与更多截图）：**[../features.md](../features.md)**。
