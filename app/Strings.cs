using System;
using System.Collections.Generic;
using System.Globalization;
using System.Runtime.InteropServices;
using Avalonia;
using Avalonia.Controls;

namespace Gx80Installer;

/// <summary>
/// The installer's own words, in every language it speaks. One table, so a key cannot exist in one language and be
/// missing in another.
///
/// The window asks for these through <c>{DynamicResource S.Something}</c>: <see cref="Apply"/> puts the whole table
/// into the application's resources at startup, which is the only moment the language can change. Code that has no
/// XAML to bind (the view model's labels) calls <see cref="Get"/> instead.
///
/// Which language: NOVA_LANG wins, then the usual locale variables, then the operating system itself. The project
/// is built with InvariantGlobalization, so <see cref="CultureInfo.CurrentUICulture"/> is always the invariant one
/// and cannot be asked; on Windows the user's UI language comes from the system call below.
/// </summary>
public static class Strings
{
    /// <summary>Every string the app shows, in the order the screens use them: key, English, Chinese.</summary>
    private static readonly (string Key, string En, string Zh)[] Table =
    {
        // ---- the window's frame
        ("S.WindowTitle",     "NOVA Installer", "NOVA 安装程序"),
        ("S.Installer",       "Installer", "安装程序"),
        ("S.Details",         "Details", "详情"),
        ("S.DetailsSupport",  "Details (for support)", "详细信息（给支持人员看）"),
        ("S.CameraFound",     "✓ Camera found", "✓ 已找到相机"),
        ("S.LogFile",         "Log file:", "日志文件："),
        ("S.Close",           "Close", "关闭"),
        ("S.OpenLogFolder",   "Open the log folder", "打开日志文件夹"),
        ("S.WhatNext",        "What to do next", "接下来做什么"),

        // ---- the welcome screen
        ("S.WelcomeTitle",    "Get your Lumix ready for NOVA", "让你的 Lumix 准备好跑 NOVA"),
        ("S.WelcomeBody",
            "The installer puts NOVA's firmware on your camera, once. It takes about half an hour and tells you "
            + "exactly what to do at every step.",
            "安装程序会把 NOVA 的固件装到你的相机上，只装一次。整个过程大约半小时，每一步都会明确告诉你该做什么。"),
        ("S.WelcomeRemove",
            "Already have NOVA and want Panasonic's firmware back? Choose Remove NOVA.",
            "已经装了 NOVA，想换回松下固件？选“卸载 NOVA”。"),
        ("S.HaveReady",       "Have these ready", "准备好这些东西"),
        ("S.Ready1",          "Your camera, with a fully charged battery.", "你的相机，电池要充满。"),
        ("S.Ready2",          "Its USB cable.", "它的 USB 线。"),
        ("S.Ready3",
            "Its SD card, formatted in the camera (MENU › Setup › Format) with one photo taken, and a card reader "
            + "for this computer.",
            "它的 SD 卡，已经在相机里格式化过（MENU › 设置 › 格式化）并拍过一张照片；还要一个接这台电脑的读卡器。"),
        ("S.Ready4",
            "Panasonic's firmware file for your camera (GX80_V12.bin for version 1.2). The installer asks for it.",
            "你相机的松下固件文件（1.2 版是 GX80_V12.bin）。安装程序会向你要。"),
        ("S.InstallNova",     "Install NOVA", "安装 NOVA"),
        ("S.RemoveNova",      "Remove NOVA", "卸载 NOVA"),
        ("S.TryDemo",         "Try it with a simulated camera", "用模拟相机试一遍"),

        // ---- the working screen and the file question
        ("S.PleaseWait",      "Please wait. You don't need to do anything.", "请稍等。你不需要做任何事。"),
        ("S.CardPlaceholder", "Choose your SD card…", "选择你的 SD 卡…"),
        ("S.DropFile",        "Drop the file here", "把文件拖到这里"),
        ("S.ChooseFile",      "Choose the file…", "选择文件…"),
        ("S.ChooseFileTitle", "Choose the file", "选择文件"),
        ("S.ChooseNamed",     "Choose {0}", "选择 {0}"),
        ("S.FirmwareFileType", "Firmware (.bin or .zip)", "固件文件（.bin 或 .zip）"),
        ("S.OpenPanasonic",   "Open Panasonic's page", "打开松下的页面"),
        ("S.DontHaveIt",      "I don't have it", "我没有这个文件"),

        // ---- the words the view model needs (no XAML to bind them to)
        ("VM.Starting",       "Starting…", "正在启动…"),
        ("VM.Working",        "Working…", "正在处理…"),
        ("VM.OneMoment",      "One moment…", "请稍等…"),
        ("VM.Continue",       "Continue", "继续"),
        ("VM.Cancel",         "Cancel", "取消"),
        ("VM.Yes",            "Yes", "是"),
        ("VM.No",             "No", "否"),
        ("VM.DoneContinue",   "Done, continue", "做完了，继续"),
        ("VM.UpdateProgress", "Update in progress", "正在更新"),
        ("VM.Restarted",      "The camera restarted by itself", "相机自己重启了"),
        ("VM.SomethingElse",  "Something else happened", "出现了别的情况"),
        ("VM.NeedFirmware",   "We need Panasonic's firmware file", "需要松下的固件文件"),
        ("VM.DownloadHint",
            "Download {0} from Panasonic's support page (unpack it if it came as an .exe or .zip), then choose it "
            + "here. The installer checks that it is the genuine file.",
            "从松下的支持页面下载 {0}（如果是 .exe 或 .zip 就先解开），然后在这里选中它。安装程序会校验它是不是真正的原厂文件。"),
        ("VM.AllDone",        "All done. Your camera is ready for NOVA.", "全部完成。你的相机已经可以跑 NOVA 了。"),
        ("VM.DemoDone",       "Demo finished. Nothing was changed.", "演示结束，没有改动任何东西。"),
        ("VM.EngineFailed",   "The installer engine could not be started.", "安装程序的核心没能启动。"),
        ("VM.FilesIncomplete",
            "The installer files are incomplete. Download the installer again and keep its folder together.",
            "安装文件不完整。请重新下载安装程序，并保持它整个文件夹在一起。"),
        ("VM.EngineStopped",  "The installer engine stopped unexpectedly (exit code {0}).",
                              "安装程序的核心意外退出（退出码 {0}）。"),

        // ---- the road ahead, until the engine reports its own stages
        ("VM.PhaseConnect",     "Connect", "连接"),
        ("VM.PhaseBackUp",      "Back up", "备份"),
        ("VM.PhaseUpdate1",     "Update 1", "更新 1"),
        ("VM.PhaseUpdate2",     "Update 2", "更新 2"),
        ("VM.PhasePrepareCard", "Prepare card", "准备卡"),
        ("VM.PhaseRemove",      "Remove", "恢复"),
        ("VM.PhaseFinish",      "Finish", "完成"),
    };

    private static Dictionary<string, string> _text = new();

    /// <summary>"en" or "zh": decided once, when the app starts.</summary>
    public static string Language { get; private set; } = "en";

    /// <summary>The string for <paramref name="key"/> in the language that is in use.</summary>
    public static string Get(string key) => _text.TryGetValue(key, out var s) ? s : key;

    /// <summary><see cref="Get"/> with <see cref="string.Format(string, object[])"/> applied.</summary>
    public static string Format(string key, params object[] args)
    {
        try { return string.Format(Get(key), args); }
        catch (FormatException) { return Get(key); }
    }

    /// <summary>Pick the language and put the whole table into the application's resources, so that the window's
    /// <c>{DynamicResource S.Something}</c> bindings resolve.</summary>
    public static void Apply(Application app)
    {
        Language = Detect();
        var dict = new ResourceDictionary();
        foreach (var (key, en, zh) in Table)
        {
            _text[key] = Language == "zh" ? zh : en;
            dict[key] = _text[key];
        }
        app.Resources.MergedDictionaries.Add(dict);
    }

    // ---------------------------------------------------------------- which language
    private static string? Normalize(string? code)
    {
        if (string.IsNullOrWhiteSpace(code)) return null;
        var c = code.Trim().ToLowerInvariant().Replace('_', '-').Split('.')[0];
        if (c == "zh" || c.StartsWith("zh-", StringComparison.Ordinal) || c.StartsWith("chinese", StringComparison.Ordinal))
            return "zh";
        if (c == "en" || c.StartsWith("en-", StringComparison.Ordinal)) return "en";
        return null;
    }

    private static string? SystemLanguage()
    {
        // Windows does not put the user's UI language into the environment. The low ten bits of the answer are the
        // primary language id, and 4 is Chinese.
        if (!OperatingSystem.IsWindows()) return null;
        try { return (GetUserDefaultUILanguage() & 0x3FF) == 0x04 ? "zh" : "en"; }
        catch (Exception) { return null; }
    }

    [DllImport("kernel32.dll")]
    private static extern ushort GetUserDefaultUILanguage();

    private static string Detect()
    {
        foreach (var code in new[]
                 {
                     Environment.GetEnvironmentVariable("NOVA_LANG"),
                     Environment.GetEnvironmentVariable("LANGUAGE"),
                     Environment.GetEnvironmentVariable("LC_ALL"),
                     Environment.GetEnvironmentVariable("LC_MESSAGES"),
                     Environment.GetEnvironmentVariable("LANG"),
                 })
        {
            var n = Normalize(code);
            if (n != null) return n;
        }
        return SystemLanguage() ?? "en";
    }
}
