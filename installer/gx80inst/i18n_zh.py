"""中文文案表。

键是 `gx80inst` 里英文原句的**逐字**原文（包括省略号、撇号和句末句号），值是同一句话的中文。查找由
`i18n.t()` 在界面层做精确匹配：没有条目就原样显示英文，所以这里少一条不会出错，只是那一句还是英文。

写新句子时遵守两条，否则会悄悄退回英文：

* 含运行时数据的句子写成 `%s` / `%d` 模板，用 `t("Update %d of %d") % (i, n)` 填；
* 由几段拼起来的句子用 `i18n.tjoin()` 分段翻译再拼，不要把拼好的整段当作键。

`python -m unittest tests.test_i18n` 会把源码里所有界面字符串和这张表对一遍，列出漏掉的句子。
"""

TEXTS = {
    # ---------------------------------------------------------------- 原生界面的各个屏幕
    # 开始：做什么
    "What would you like to do?": "你想做什么？",
    "Install NOVA on your camera, or remove it and put Panasonic's firmware back.":
        "在相机上安装 NOVA，或者卸载它、恢复松下的原厂固件。",
    "Install NOVA": "安装 NOVA",
    "Remove NOVA (back to Panasonic firmware)": "卸载 NOVA（恢复松下固件）",
    # 风险确认
    "Before we start": "开始之前",
    "Unofficial community project. No warranty. Not made or supported by Panasonic.":
        "这是非官方的社区项目，不提供任何担保，也不是松下制作或支持的。",
    "The camera's firmware will be replaced. If the camera loses power while it writes its firmware, it may never start again, and no repair method is known.":
        "相机的固件会被替换。如果相机在写入固件的过程中断电，它可能再也开不了机，"
        "而且目前没有已知的修复办法。",
    "I understand, continue": "我明白，继续",
    "Cancel": "取消",
    "My camera battery is fully charged, and I accept the risk.": "相机电池已经充满，我接受这个风险。",
    # 连接相机
    "Connect your camera": "连接相机",
    "Plug the USB cable into the camera and straight into this computer (not into a hub).":
        "把 USB 线插到相机上，另一头直接插到这台电脑（不要经过 USB 集线器）。",
    "Turn the mode dial to P.": "把模式拨盘转到 P。",
    "Switch the camera on.": "打开相机。",
    "The camera is connected and on": "相机已连接并开机",
    # 找不到相机
    "We can't reach the camera": "连不上相机",
    "The computer does not see the camera.": "这台电脑没有识别到相机。",
    "Switch the camera off.": "关闭相机。",
    "Hold down PLAYBACK, AF/AE LOCK and the RIGHT arrow together.":
        "同时按住 PLAYBACK（回放）、AF/AE LOCK 和右方向键。",
    "Switch the camera on while holding them, and let go when the screen comes on.":
        "保持按住的同时打开相机，屏幕亮起后松开。",
    "Unplug the USB cable and plug it in again.": "拔下 USB 线，再重新插上。",
    "Switch the camera off and on.": "把相机关掉再打开。",
    "Try again": "重试",
    "Stop": "停止",
    # SD 卡：插进来 / 找不到
    "Put the SD card in this computer": "把 SD 卡插到这台电脑上",
    "The installer prepares the card for the update.": "安装程序要在这张卡上准备更新需要的文件。",
    "Take the SD card out of the camera.": "从相机里取出 SD 卡。",
    "Put it in the card reader of this computer.": "把它插到这台电脑的读卡器里。",
    "The card is in the computer": "卡已经插到电脑上了",
    "We can't find the card": "找不到这张卡",
    "Make sure the card is pushed all the way into the reader.": "确认卡已经插到底。",
    "If the card is new, format it in the camera first (MENU › Setup › Format) and take one photo.":
        "如果这是新卡，请先在相机里格式化（MENU › 设置 › 格式化），并拍一张照片。",
    "Then put it in this computer again.": "然后再把它插回这台电脑。",
    # SD 卡：从列表里选
    "Which one is your camera's SD card?": "哪一张是你相机的 SD 卡？",
    "Pick the card from the list and check its name and size. The installer only writes to the card you choose here.":
        "从列表里选一张卡，核对它的名字和容量。安装程序只会写入你在这里选中的那一张。",
    "Use this card": "就用这张卡",
    "Refresh the list": "刷新列表",
    # 准备相机
    "Get the camera ready": "把相机准备好",
    "The card is ready. Now it goes back in the camera.": "卡已经准备好了，现在把它放回相机。",
    "Take the SD card out of the computer (the installer has already ejected it safely).":
        "把 SD 卡从电脑上取下（安装程序已经安全弹出）。",
    "Eject the SD card from the computer (right-click it, then Eject).":
        "在电脑上弹出 SD 卡（右键点击它，然后选“弹出”）。",
    "Put the card in the camera.": "把卡放进相机。",
    "Take the battery out, wait 10 seconds, and put it back. It must be fully charged.":
        "取出电池，等 10 秒，再装回去。电池必须充满。",
    "Switch the camera on (mode dial on P) and plug the USB cable in.":
        "打开相机（模式拨盘在 P），插上 USB 线。",
    "The camera is ready": "相机准备好了",
    # 调出更新提示
    "Open the update question": "调出更新提示",
    "The camera should now offer to update its firmware. Do not answer it yet.":
        "相机现在应该会提示更新固件。先不要回答它。",
    "Press the PLAYBACK button on the camera.": "按一下相机上的 PLAYBACK（回放）键。",
    "A question about updating the firmware appears on the camera's screen.":
        "相机的屏幕上会出现是否更新固件的询问。",
    "Yes, I see the question": "是的，我看到这个提示了",
    "No, nothing happened": "没有，什么也没出现",
    # 开始更新（红色按钮）
    "Ready to update": "可以开始更新了",
    "Ready for update %d of %d": "可以开始第 %d 次更新（共 %d 次）",
    "The camera will now rewrite its firmware. This takes a few minutes.":
        "相机现在会重写自己的固件，需要几分钟。",
    "First the installer unlocks the camera over USB (temporary: taking the battery out undoes it).":
        "安装程序会先通过 USB 解锁相机（临时性的：取出电池就恢复原状）。",
    "If an error appears or the bar stops early, the camera keeps its old firmware.":
        "如果出现错误或者进度条提前停住，相机会保留原来的固件。",
    "Start the update": "开始更新",
    "I understand: until the camera has restarted by itself I will not switch it off, open the battery or card door, or touch the cable.":
        "我明白：在相机自己重启之前，我不会关机、不会打开电池仓或卡盖，也不会碰 USB 线。",
    # 相机上的更新过程
    "Start the update on the camera": "在相机上开始更新",
    "Do not switch the camera off, open the battery or card door, or touch the cable until it has restarted by itself.":
        "在相机自己重启之前，请不要关机、不要打开电池仓或卡盖、不要碰 USB 线。",
    "Unplug the USB cable (this update does not need it).": "拔下 USB 线（这次更新不需要它）。",
    "On the camera, choose Yes and press MENU/SET.": "在相机上选“是”，按 MENU/SET。",
    "A progress bar fills up. It takes a few minutes.": "进度条会一点点走满，需要几分钟。",
    "Wait until the camera restarts by itself.": "等到相机自己重启。",
    "The camera restarted by itself": "相机自己重启了",
    "Something else happened": "出现了别的情况",
    # 重新连接
    "Reconnect the camera": "重新连接相机",
    "Almost there. This checks that the update worked.": "快好了。这一步是确认更新成功了。",
    "Leave the USB cable plugged in.": "USB 线保持插着。",
    "Plug the USB cable back in.": "把 USB 线重新插上。",
    "Do not press PLAYBACK: the camera would offer the update again (if it does, choose No).":
        "不要按 PLAYBACK：相机会再次提示更新（如果提示了，请选“否”）。",
    "Do not press PLAYBACK.": "不要按 PLAYBACK。",
    "The camera is on and connected": "相机已开机并连上电脑",
    # 最后一次冷启动
    "One last restart": "最后一次重启",
    "This checks that everything is in place after a cold start.":
        "这一步是在冷启动之后确认一切都就位。",
    "Put the SD card back in the camera.": "把 SD 卡放回相机。",
    "Take the battery out, wait 10 seconds, and put it back.": "取出电池，等 10 秒，再装回去。",
    "Leave the SD card in the camera.": "SD 卡留在相机里。",
    "Check that the card is all the way in.": "确认卡已经插到底。",
    "Switch the camera on and plug the USB cable in.": "打开相机，插上 USB 线。",
    # 补做 SD loader 测试
    "One more check on the SD card": "再检查一次 SD 卡",
    "The firmware is installed. One check did not pass yet: the camera could not read a small test file from the SD card. This is safe to repair: the installer writes that file again, makes sure it really is on the card, and then the camera is restarted to check.":
        "固件已经装好了，但还有一项检查没过：相机没能从 SD 卡里读到一个很小的测试文件。"
        "这个可以安全地修：安装程序会重新写这个文件，确认它真的在卡上，然后重启相机再检查一次。",
    "Continue": "继续",
    # 卸载
    "Remove NOVA": "卸载 NOVA",
    "This removes NOVA and puts Panasonic's own firmware back. Unofficial community project, no warranty.":
        "这一步会移除 NOVA，装回松下原厂固件。非官方社区项目，不提供担保。",
    "The camera rewrites its firmware once. If it loses power while it writes, it may never start again, and no repair method is known. Keep a fully charged battery in and do not touch anything until it has restarted by itself.":
        "相机会重写一次固件。如果写入过程中断电，它可能再也开不了机，而且目前没有已知的修复办法。"
        "请装上充满电的电池，在它自己重启之前不要碰任何东西。",
    "Put Panasonic's firmware back": "恢复松下的固件",
    "The camera will now rewrite its firmware with Panasonic's. This takes a few minutes. If an error appears or the bar stops early, the camera keeps its current firmware.":
        "相机现在会用松下的固件重写自己，需要几分钟。如果出现错误或者进度条提前停住，"
        "相机会保留当前的固件。",
    "This checks that Panasonic's firmware is back.": "这一步是确认松下的固件已经恢复。",
    # Linux 的 USB 权限
    "Allow access to the camera": "允许访问相机",
    "Linux needs your permission before a program may talk to the camera over USB. This installs one small rule, once. Your password is asked by the system, not by this installer.":
        "Linux 需要你授权之后，程序才能通过 USB 和相机通信。这会安装一条很小的规则，只装一次。"
        "密码由系统向你索取，安装程序不会问。",
    "Allow": "允许",
    "Not now": "现在不要",

    # ---------------------------------------------------------------- 顶部的大阶段
    "Connect": "连接",
    "Back up": "备份",
    "Update": "更新",
    "Update %d": "更新 %d",
    "Update 1": "更新 1",
    "Update 2": "更新 2",
    "Prepare card": "准备卡",
    "Remove": "恢复",
    "Finish": "完成",

    # ---------------------------------------------------------------- 相机摘要条
    "Camera": "相机",
    "Firmware": "固件",
    "Region": "区域",
    "Battery": "电池",
    "full": "已充满",
    "not full": "未充满",

    # ---------------------------------------------------------------- 忙碌提示
    "Checking your camera…": "正在检查相机…",
    "Reading its model, firmware and battery. Nothing is changed.":
        "读取它的型号、固件和电池。不会改动任何东西。",
    "Preparing the firmware files…": "正在准备固件文件…",
    "Building the update files from Panasonic's firmware. This takes about half a minute.":
        "用松下的固件生成更新文件，大约需要半分钟。",
    "Saving a safety copy…": "正在保存安全副本…",
    "Copying your camera's calibration to this computer. Nothing is changed on the camera. Keep the camera connected and switched on.":
        "正在把相机的校准数据复制到这台电脑。相机上的东西不会被改动。请保持相机连接并开机。",
    "Copying your camera's calibration to this computer. Nothing is changed on the camera. This takes a few minutes: keep the camera connected and switched on.":
        "正在把相机的校准数据复制到这台电脑。相机上的东西不会被改动。这需要几分钟：请保持相机连接并开机。",
    "(demo) Nothing is read from the camera.": "（演示）不会从相机读取任何东西。",
    "Looking for the card…": "正在查找 SD 卡…",
    "Preparing the SD card…": "正在准备 SD 卡…",
    "Putting NOVA on the card…": "正在把 NOVA 写入 SD 卡…",
    "Copying and checking the files. Do not remove the card.": "正在复制并校验文件。请不要拔卡。",
    "(demo) Nothing is written.": "（演示）不会写入任何东西。",
    "Preparing the camera…": "正在准备相机…",
    "Unlocking the camera for the project's update. This is temporary: it disappears if the battery is taken out.":
        "正在为项目固件解锁相机。这是临时的：取出电池就会消失。",

    # ---------------------------------------------------------------- 相机状态（出现在句子里）
    "Panasonic firmware, nothing installed yet": "松下原厂固件，还没有安装任何东西",
    "first update done, second update still to do": "第一次更新已完成，第二次还没做",
    "project firmware installed": "已安装项目固件",
    "changed in a way the installer does not know": "被改动过，安装程序无法识别",

    # ---------------------------------------------------------------- 结束画面
    "What to do next": "接下来做什么",
    "DONE: the project firmware for %s is installed. Next: ":
        "完成：%s 的项目固件已经装好了。接下来：",
    "remove the region/video restrictions (REGION-UNLOCK.md), then ":
        "解除区域/视频限制（见 REGION-UNLOCK.md），然后",
    "NOVA %s is on the card. ": "卡上已经放好 NOVA %s。",
    "put the NOVA files on the card (guide, 'After installing'). ":
        "把 NOVA 的文件放到卡上（见指南里的“安装之后”）。",
    "DONE: NOVA was removed; the camera is back to Panasonic firmware %s.":
        "完成：NOVA 已卸载，相机回到了松下固件 %s。",
    "NOVA is gone. To use NOVA again, run this installer and choose Install.":
        "NOVA 已经不在了。想再用 NOVA 时，运行这个安装程序并选“安装”。",
    "You can take the card out; the camera now starts with Panasonic's firmware.":
        "你可以把卡取出来了；相机现在会用松下的固件启动。",
    "Put the SD card back in the camera": "把 SD 卡放回相机",
    "Eject the SD card safely, put it back in the camera": "安全弹出 SD 卡，再把它放回相机",
    " and switch it on. NOVA starts by itself from the card.": "，然后开机。NOVA 会自己从卡上启动。",
    "Put the NOVA files on the SD card (see the guide), then put it in the camera and switch on.":
        "把 NOVA 的文件放到 SD 卡上（见指南），然后放进相机并开机。",
    "Optional: your camera still has its regional video restrictions. REGION-UNLOCK.md explains how to remove them.":
        "可选：你的相机还带着区域视频限制。REGION-UNLOCK.md 里写了怎么解除。",
    "DONE: the project firmware is installed": "完成：项目固件已经装好了",
    "NOT DONE: this camera cannot be used (see PROBLEM above). Nothing was changed.":
        "没有完成：这台相机不能用（见上面的 PROBLEM）。没有改动任何东西。",
    "NOT DONE: the camera could not be checked (see PROBLEM above).":
        "没有完成：没能检查这台相机（见上面的 PROBLEM）。",
    "DONE: the camera already has Panasonic's firmware (NOVA is not installed).":
        "完成：这台相机已经是松下固件（没有安装 NOVA）。",
    "NOT INSTALLED: the camera has %s.": "没有安装：相机的状态是“%s”。",
    "NOT DONE: this computer is not ready (see PROBLEM above). Nothing was changed.":
        "没有完成：这台电脑还没准备好（见上面的 PROBLEM）。没有改动任何东西。",
    "NOT DONE: see the details.": "没有完成：请看下面的详细信息。",
    "DONE.": "完成。",
    " The camera has no regional video restrictions.": " 相机没有区域视频限制。",
    " The camera still has its regional video restrictions (see REGION-UNLOCK.md).":
        " 相机仍然带着区域视频限制（见 REGION-UNLOCK.md）。",

    # ---------------------------------------------------------------- 出问题之后怎么办
    "WHAT TO DO NOW": "现在怎么办",
    "The installer could not continue. Nothing irreversible was done.":
        "安装程序无法继续。没有做任何不可逆的操作。",
    "- Read the PROBLEM / ERROR line above: it says what to fix.":
        "- 读一下上面的 PROBLEM / ERROR 那一行：它写明了要修什么。",
    "- Camera not found: check the cable, switch the camera off and on, try the":
        "- 找不到相机：检查线，把相机关掉再打开，试试",
    "  service-mode start the installer describes.": "  安装程序里说的工程模式开机方法。",
    "- Then start the installer again. It continues from where the camera is.":
        "- 然后重新运行安装程序。它会从相机当前的状态接着做。",
    "This camera or its state is not supported (see the PROBLEM line).":
        "这台相机或它当前的状态不受支持（见 PROBLEM 那一行）。",
    "Nothing was changed. If it says the battery is not full: charge it and try again.":
        "没有改动任何东西。如果写的是电池没充满：充满后再试一次。",
    "A check did not give the expected result. The installer stopped to be safe.":
        "有一项检查没有得到预期的结果，为了安全起见安装程序停下了。",
    "- Do not try to update the camera by yourself.": "- 不要自己去更新相机。",
    "- If the camera still works normally: switch it off, take the battery out for":
        "- 如果相机还能正常用：关机，取出电池放",
    "  10 seconds, and start the installer again.": "  10 秒，然后重新运行安装程序。",
    "- If the camera does not start: send the log file (path below) to the project.":
        "- 如果相机开不了机：把日志文件（下面的路径）发给项目。",
    "A step that writes stopped part-way.": "有一个写入步骤中途停下了。",
    "- Camera RAM step: choose No on the camera, take the battery out; nothing is lost.":
        "- 相机内存那一步：在相机上选“否”，取出电池；什么都不会丢。",
    "- Card step: check the card is not locked or full, then start again.":
        "- SD 卡那一步：检查卡是不是被写保护或者满了，然后重来。",
    "- Send the log file if it happens again.": "- 如果再次发生，请把日志文件发出来。",
    "You stopped the installer. If a firmware update was running on the camera, let it":
        "你停止了安装程序。如果相机当时正在更新固件，让它自己跑完。",
    "finish by itself. Start the installer again whenever you are ready.":
        "准备好了随时可以重新运行安装程序。",
    "The installer engine could not be started.": "安装程序的核心没能启动。",
    "The installer files are incomplete. Download the installer again and keep its folder together.":
        "安装文件不完整。请重新下载安装程序，并保持它整个文件夹在一起。",

    # ---------------------------------------------------------------- 拼进句子里的片段
    "WARNING: ": "警告：",
    "Type %s to %s.": "输入 %s 以%s。",
    "Type %s and press Enter to %s (anything else stops):": "输入 %s 后按回车，%s（输入别的内容就会停下）：",
    "start the update": "开始更新",
    "Installation stopped: %s.": "安装已停止：%s。",
    "the camera did not offer the update": "相机没有提示更新",
    "the battery was not full": "电池没有充满",
    "the camera changed unexpectedly": "相机状态意外改变",
    "the update did not finish normally": "更新没有正常结束",
    "the camera is not as expected after the update": "更新后相机状态不符合预期",
    "the camera is not stock after the update": "更新后相机没有回到原厂固件",
    "the final check failed": "最后的检查没通过",
    "the camera could not be prepared": "相机没能准备好",
    "the camera is in an unknown state": "相机处于未知状态",
    "no camera card was found": "没有找到相机的 SD 卡",

    # ---------------------------------------------------------------- 中途停止 / 警告
    "STOP: the battery is not full. Charge it completely, then start again. Nothing was changed.":
        "停止：电池没充满。请完全充满后再重新开始。没有改动任何东西。",
    "STOP: the battery is not full. Charge it completely (until the charger light goes out), then start the installer again. Nothing was changed.":
        "停止：电池没充满。请完全充满（直到充电灯熄灭），然后重新运行安装程序。没有改动任何东西。",
    "STOP: after the cold start the camera is not as expected (see above). Keep the log; do not try to update the camera again.":
        "停止：冷启动之后相机和预期不一样（见上面）。保留日志；不要再尝试更新相机。",
    "STOP: the preparation step failed. On the camera choose No, switch it off and take the battery out. Nothing was written to the firmware.":
        "停止：准备步骤失败了。在相机上选“否”，关机并取出电池。固件里没有写入任何东西。",
    "Switch the camera off; nothing was changed. Start again.":
        "关掉相机；没有改动任何东西。请重新开始。",
    "Switch the camera off; nothing was changed. The card may not have been copied correctly: start the installer again.":
        "关掉相机；没有改动任何东西。卡可能没复制好：请重新运行安装程序。",
    "You reported something unexpected. If the bar is still moving, leave the camera alone until it stops.":
        "你报告了预料之外的情况。如果进度条还在动，就让它自己跑完，别碰相机。",
    "Do not press PLAYBACK now (the camera would offer the update again; if it does, choose No). If the computer shows a USB error, unplug the cable and plug it in again.":
        "现在不要按 PLAYBACK（相机会再次提示更新；如果提示了，选“否”）。如果电脑报 USB 错误，拔下线再插上。",
    "Note: the camera's SD loader test has not passed yet. The firmware is installed; the card is checked and the test repeated at the end.":
        "注意：相机的 SD 加载器测试还没通过。固件已经装好；最后会再检查一次卡并重做测试。",
    "The camera's SD loader test did not pass: the card is checked and the test file written again.":
        "相机的 SD 加载器测试没通过：会重新检查卡并重写测试文件。",
    "The project firmware is already installed on this camera. Nothing will be written to its firmware again; the installer finishes what is left (the card).":
        "这台相机已经装好了项目固件。不会再往它的固件里写任何东西；安装程序只把剩下的（SD 卡）做完。",
    "The camera was checked at the start: the firmware is installed and the SD loader works.":
        "开始时已经检查过相机：固件已安装，SD 加载器工作正常。",
    "This camera already has Panasonic's firmware: NOVA is not installed. Nothing to remove.":
        "这台相机已经是松下固件：没有安装 NOVA，不需要卸载。",
    "Your camera still applies its regional video restrictions (the developer's camera does not). To remove them, follow the service-menu procedure in REGION-UNLOCK.md (written by the project owner). The camera and NOVA work without it, with the regional restrictions.":
        "你的相机仍然启用区域视频限制（开发者那台没有）。要解除的话，按 REGION-UNLOCK.md 里的"
        "工程菜单步骤做（由项目作者写的）。不解除也可以，相机和 NOVA 照常工作，只是带着区域限制。",
    "Your camera has no regional video restrictions (like the developer's camera). Nothing to do.":
        "你的相机没有区域视频限制（和开发者那台一样）。不用做什么。",
    "This reads (does not change) the camera's factory calibration and saves it on this computer. It takes a few minutes. Keep the file private.":
        "这一步会读取（不改动）相机的出厂校准数据并存到这台电脑上，需要几分钟。请自己保管好这个文件。",
    "A copy of this camera's calibration already exists.": "这台相机的校准数据已经有一份副本了。",
    "(demo) The camera's calibration would be copied to this computer now.":
        "（演示）现在会把相机的校准数据复制到这台电脑。",
    "(demo) The project key would be written into the camera's RAM now.":
        "（演示）现在会把项目密钥写进相机的内存。",
    "(demo) The project firmware packages would be built from Panasonic's official file now.":
        "（演示）现在会用松下的官方固件生成项目固件包。",
    "(demo) In the real installation the official Panasonic firmware file is needed here. Choose any file, or none.":
        "（演示）真正的安装到这里需要松下的官方固件文件。随便选一个文件，或者不选。",
    "Eject the card safely (computer: 'Eject' / 'Safely remove'), then put it back in the camera.":
        "在电脑上安全弹出这张卡（“弹出” / “安全移除”），然后把它放回相机。",
    "The card has been ejected: take it out and put it back in the camera.":
        "卡已经弹出：取出来，放回相机。",
    "calibration backup skipped (--skip-backup)": "已跳过校准数据备份（--skip-backup）",

    # ---------------------------------------------------------------- 只出现在文字版向导里的问题
    "Remove NOVA and go back to Panasonic firmware? (No = install NOVA)":
        "要卸载 NOVA、回到松下固件吗？（选“否”= 安装 NOVA）",
    "Remove NOVA and go back to Panasonic firmware?": "要卸载 NOVA、回到松下固件吗？",
    "Do you want to continue?": "要继续吗？",
    "Try again now?": "现在重试吗？",
    "Press the PLAYBACK button on the camera. It should ask whether to update the firmware.":
        "按一下相机上的 PLAYBACK 键。它应该会问是否更新固件。",
    "Press the PLAYBACK button on the camera. The camera should ask whether to update the firmware. Do NOT answer on the camera yet.":
        "按一下相机上的 PLAYBACK 键。相机应该会问是否更新固件。先在相机上不要回答。",
    "Does the camera ask whether to update the firmware?": "相机有问是否更新固件吗？",
    "Choose Yes on the camera. Do not touch anything until it has restarted by itself.":
        "在相机上选“是”。在它自己重启之前不要碰任何东西。",
    "Type what you see when the bar is done, or OK:": "进度条走完后，把你看到的内容打出来，或者打 OK：",
    "What do you see on the camera?": "相机上显示的是什么？",
    "Now choose Yes on the camera and press MENU/SET.": "现在在相机上选“是”，按 MENU/SET。",
    "Unplug the USB cable now (this update does not need it).": "现在拔下 USB 线（这次更新不需要它）。",
    "Wait until the progress bar is full and the camera has restarted by itself. If anything else happens, type what you see.":
        "等进度条走满、相机自己重启。如果发生了别的事，把你看到的打出来。",
    "Put the card in the camera. Take the battery out, wait 10 seconds, put it back (a FULLY CHARGED battery).":
        "把卡放进相机。取出电池，等 10 秒，再装回去（电池必须充满）。",
    "Switch the camera off. Take the SD card out of the camera and put it in this computer's card reader.":
        "关闭相机。从相机里取出 SD 卡，插到这台电脑的读卡器里。",
    "No camera card found. Make sure the card is fully in the reader. If the card is new, format it in the camera first (MENU > Setup > Format) and take one photo.":
        "没有找到相机的卡。确认卡完全插进读卡器。如果这是新卡，请先在相机里格式化"
        "（MENU > 设置 > 格式化）并拍一张照片。",
    "Several cards found. Type the number of the camera's card:":
        "找到了好几张卡。请输入相机那张卡的编号：",
    "Which one is the camera's card?": "哪一张是相机的卡？",
    "When the card is in the computer,": "卡插到电脑上以后，",
    "When the camera is on,": "相机开机以后，",
    "Then press Enter.": "然后按回车。",

    # ---------------------------------------------------------------- 设备检查（命令行）
    "This computer": "这台电脑",
    "Checking this computer (no camera needed)": "正在检查这台电脑（不需要相机）",
    "Camera check (nothing is changed)": "检查相机（不会改动任何东西）",
    "Read-only check. Nothing is written to the camera.": "只读检查。不会往相机里写任何东西。",
    "DRY RUN: nothing is written to the camera, the card or anywhere else.":
        "试运行：不会往相机、SD 卡或任何地方写入。",
    "The camera is ": "相机是",
    "  PROBLEM: Python 3.8 or newer is needed.": "  问题：需要 Python 3.8 或更新的版本。",
    "  PROBLEM: libusb-1.0 is needed to talk to the camera. Download the installer again (it carries its own copy).":
        "  问题：和相机通信需要 libusb-1.0。请重新下载安装程序（它自带一份）。",
    "Computer check: %s": "电脑检查：%s",
    "passed": "通过",
    "NOT passed": "未通过",
    "Result: %s": "结果：%s",
    "ready": "就绪",
    "NOT READY (see the problems above)": "未就绪（见上面的问题）",
    "Stopped at your request. Nothing more was done.": "按你的要求停止了。没有再做任何事。",
    "NOT DONE: see the messages above.": "没有完成：见上面的提示。",
    "OK: this camera can be used (%s).": "可以：这台相机能用（%s）。",
    "NOT USABLE: see PROBLEM above. Nothing was changed.": "不能用：见上面的 PROBLEM。没有改动任何东西。",
    "Prepares a Lumix GX80 / GX85 / GX7 Mark II for NOVA. You need: the camera with a FULLY CHARGED battery, its USB cable, its SD card and a card reader on this computer.":
        "为 NOVA 准备一台 Lumix GX80 / GX85 / GX7MK2（日版 GX85）。你需要：相机（电池必须充满）、"
        "它的 USB 线、它的 SD 卡，以及这台电脑上的读卡器。",
    "DEMO: simulated camera and card. Nothing is read from or written to any device.":
        "演示：模拟的相机和 SD 卡。不会从任何设备读取，也不会往任何设备写入。",
    "\nStopped (Ctrl+C).": "\n已停止（Ctrl+C）。",

    # ---------------------------------------------------------------- SD 卡写入过程的细节
    "  nothing to do": "  没有需要做的事",
    "[dry-run] the card was not changed.": "[试运行] 没有改动这张卡。",
    "Change the card as listed above?": "按上面列出的内容改动这张卡吗？",
    "Making sure everything has reached the card ...": "正在确认所有内容都已经写到卡上……",
    "  checked again after unmounting and mounting the card: all files are on it":
        "  卸载并重新挂载之后又检查了一遍：所有文件都在卡上",
    "  (the card could not be mounted again to check it; it was flushed when unmounted)":
        "  （卡没能重新挂载来做检查；卸载时已经刷写过）",

    # ---------------------------------------------------------------- 写项目密钥
    "  The project key is already in the camera's RAM; nothing written.":
        "  项目密钥已经在相机内存里了；没有写入。",
    "  STOP: the key block is not the expected official block; nothing written.":
        "  停止：密钥块不是预期的官方内容；没有写入。",
    "  STOP: internal check of the expected block failed; nothing written.":
        "  停止：对预期内容的内部校验没通过；没有写入。",
    "  [dry-run] would write the project key into the camera's RAM (built-in, same method as gx80_pubkey_patch.py)":
        "  [试运行] 会把项目密钥写进相机内存（内置实现，和 gx80_pubkey_patch.py 同样的方法）",
    "  [dry-run] would patch the program, raise the header version by one and sign with the project key":
        "  [试运行] 会修改程序、把头部版本号加一，并用项目密钥签名",
    "The quick copy does not look like the camera's calibration; using the slow method.":
        "这份快速副本看起来不像相机的校准数据；改用慢速方式。",
}
