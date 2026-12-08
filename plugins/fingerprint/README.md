# Electron Fingerprint Anti-Detect Plugin (`plugins/fingerprint`)

将 [`adryfish/fingerprint-chromium`](https://github.com/adryfish/fingerprint-chromium) 的 C++ 源码级防检测补丁以**独立补丁插件**的形式移植到 Electron 中，并抹平 Electron 与标准 Chrome 的核心差异，同时将对 Electron 原生代码的侵入压到最低，方便日后平滑升级 Electron 大版本。

---

## 架构设计（极简侵入，插件化维护）

- **零污染上游 `patches/`**：不修改 Electron 原有的 `patches/chromium/`、`patches/v8/` 和 `patches/config.json`，所有指纹 C++ 补丁独立存放在 `plugins/fingerprint/patches/` 下。
- **不破坏 Electron 的 `UPSTREAM_HEAD`**：`apply.py` 使用独立的 git ref（`refs/patches/plugin-fingerprint-<name>-base`）记录基线，支持随时独立 `apply` / `reset` / `export`，与 Electron 自身的 `export_all_patches.py` 完全兼容。
- **对 Electron 源码仅 2 处最小修改（共 +27 行）**，且同步在 `plugins/fingerprint/patches/electron/` 存档为可重放补丁：
  1. `DEPS`（+10 行）：在 `patch_chromium` hook 后挂载 `patch_fingerprint_plugin`，`gclient sync` / `e sync` 时自动打上插件补丁（可通过 `ELECTRON_DISABLE_FINGERPRINT_PLUGIN=1` 一键跳过）。
  2. `shell/common/application_info.cc`（+17 行）：当启用 `--fingerprint*` 或 `--fingerprint-chrome-ua` 开关时，`GetApplicationUserAgent()` 直接委托给 `embedder_support::GetUserAgent()`，彻底抹除 `Electron/<ver>` 与 `AppName/<ver>`，使 HTTP `User-Agent`、`navigator.userAgent`、`Sec-CH-UA` 与 `navigator.userAgentData` 全链路保持与真 Chrome 一致。不传开关时 100% 保留原版 Electron 行为。

---

## 版本对应关系

| 组件 | 版本 |
| --- | --- |
| Electron 分支 | `42-x-y` |
| Chromium 版本 | `148.0.7778.280` |
| 上游补丁来源 | `adryfish/fingerprint-chromium` (`148.0.7778.215`) |

---

## 目录结构

```text
plugins/fingerprint/
├── plugin.json                     # 插件元数据
├── apply.py                        # 补丁管理 CLI (apply / reset / export / check / apply-electron)
├── gn/
│   ├── release.gn                  # Release GN 参数（关闭上游 PGO，开启 Chrome 编解码与 V8 salt）
│   └── testing.gn                  # Component/Testing GN 参数
└── patches/
    ├── config.json                 # 插件补丁映射（src + src/v8）
    ├── chromium/                   # 21 个 Chromium C++ 补丁（git-am mbox 格式）
    │   ├── .patches
    │   ├── 000-add-components-ungoogled.patch
    │   ├── 001-bromite-client-rects-and-measuretext.patch
    │   ├── 002-bromite-canvas-image-data-noise.patch
    │   ├── 003-add-fingerprint-switches.patch
    │   ├── 004-user-agent-fingerprint.patch
    │   ├── 005-audio-fingerprint.patch
    │   ├── 006-hardware-concurrency-fingerprint.patch
    │   ├── 007-font-fingerprint.patch
    │   ├── 008-shadow-root.patch
    │   ├── 009-webdriver.patch
    │   ├── 010-headless.patch
    │   ├── 011-gpu-info.patch
    │   ├── 012-canvas-get-image-data.patch
    │   ├── 013-canvas-toDataURL.patch
    │   ├── 014-client-rects.patch
    │   ├── 015-canvas-measure-text.patch
    │   ├── 016-webgl-readPixels.patch
    │   ├── 017-timezone.patch
    │   ├── 018-webgl-getparameter-timing.patch
    │   ├── 019-device-memory-cap.patch
    │   └── 020-gn-deps-ungoogled-switches.patch
    ├── v8/                         # 1 个独立 V8 补丁（Electron 将 src/v8 作为独立子仓）
    │   ├── .patches
    │   └── 001-disable-runtime-enable.patch
    └── electron/                   # 针对 Electron 本身的 2 个最小接入补丁（升级时可一键重放）
        ├── .patches
        ├── 001-electron-chrome-ua.patch
        └── 002-deps-fingerprint-hook.patch
```

### 相比上游 `fingerprint-chromium` 所做的 Electron 专属适配

1. **拆分 `v8` 补丁**：将 `001-disable-runtime.enable.patch` 剥离 `v8/` 路径前缀，作为独立补丁应用到 `src/v8`。
2. **剔除 `chrome/` 无关补丁**：移除 Bromite 补丁中针对 `chrome/browser/about_flags.cc` 和 `chrome/browser/bromite_flag_entries.h` 的改动（Electron 不编译该目录）。
3. **解除对 `ungoogled-chromium` 其他非指纹补丁的上下文耦合**：重新基于原版 Chromium 148 适配了 `navigator_ua.cc` 与 `webgl_rendering_context_base.cc`。
4. **补全 GN 依赖（`020-gn-deps-ungoogled-switches.patch`）**：为 `//components/embedder_support:user_agent`、`//third_party/blink/common`、`//third_party/blink/renderer/core:prerequisites` 显式补充 `//components/ungoogled:ungoogled_switches`，确保 `is_component_build = true` 和 `gn check` 均能编译链接通过。
5. **格式标准化**：所有补丁转换为 Electron `git am` 要求的标准 mbox 格式（`--zero-commit --full-index`）。

---

## 构建指南

> **硬件要求提示**：完整拉取与编译 Chromium + Electron 源码通常需要 **120GB+ 可用磁盘空间** 和 **32GB+ 内存**（建议在 Linux/macOS/Windows 工作站或云端构建机上执行）。

### 方式 A：使用 `@electron/build-tools`（推荐）

```bash
npm i -g @electron/build-tools

# 初始化构建环境（指向你的 fork 分支 42-x-y-fingerprint）
e init fingerprint-release -i release --root=/path/to/electron-build \
  --fork=thinkincloud/electron

cd /path/to/electron-build/src/electron
git fetch origin 42-x-y-fingerprint
git checkout 42-x-y-fingerprint

# 同步 Chromium/V8 并自动执行 patch_chromium + patch_fingerprint_plugin
e sync

# 使用插件提供的 GN 参数生成构建配置并编译打包
cd /path/to/electron-build/src
gn gen out/FingerprintRelease \
  --args='import("//electron/plugins/fingerprint/gn/release.gn")'
ninja -C out/FingerprintRelease electron:electron_dist_zip
```

### 方式 B：原生 `depot_tools` (`gclient` + `gn` + `ninja`)

```bash
mkdir electron-build && cd electron-build
cat > .gclient << 'EOF'
solutions = [
  {
    "name": "src/electron",
    "url": "https://github.com/thinkincloud/electron.git@42-x-y-fingerprint",
    "deps_file": "DEPS",
    "managed": False,
    "custom_deps": {},
    "custom_vars": {},
  },
]
EOF

gclient sync --with_branch_heads --with_tags

cd src
gn gen out/FingerprintRelease \
  --args='import("//electron/plugins/fingerprint/gn/release.gn")'
ninja -C out/FingerprintRelease electron:electron_dist_zip
```

编译完成后，产物位于 `src/out/FingerprintRelease/dist.zip`。

---

## 运行时使用方式（防检测参数）

可以在启动 Electron 进程时通过命令行传入，或在主进程 `app.whenReady()` 之前用 `app.commandLine.appendSwitch` 设置（`003-add-fingerprint-switches.patch` 会自动透传至所有 Renderer 进程）：

```js
const { app, BrowserWindow } = require('electron');

// 1. 启用 C++ 层确定性指纹种子（同时自动切换为标准 Chrome UA，去掉 Electron/x.x.x）
app.commandLine.appendSwitch('fingerprint', '10086');
app.commandLine.appendSwitch('fingerprint-platform', 'windows');       // windows | macos | linux
app.commandLine.appendSwitch('fingerprint-platform-version', '15.0.0');
app.commandLine.appendSwitch('fingerprint-brand', 'Chrome');           // Chrome | Edge | Opera | Vivaldi
app.commandLine.appendSwitch('fingerprint-hardware-concurrency', '8');
app.commandLine.appendSwitch('timezone', 'America/Los_Angeles');

// 2. 建议配合的反检测常规开关
app.commandLine.appendSwitch('disable-blink-features', 'AutomationControlled');
app.commandLine.appendSwitch('force-webrtc-ip-handling-policy', 'disable_non_proxied_udp');

app.whenReady().then(() => {
  const win = new BrowserWindow({
    width: 1280,
    height: 800,
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      partition: 'persist:profile_10086',
    },
  });
  win.loadURL('https://abrahamjuliot.github.io/creepjs/');
});
```

### 支持的全部命令行开关

| 开关 | 说明 |
| --- | --- |
| `--fingerprint=<seed>` | 指纹随机种子（整数，决定 Canvas/WebGL/Audio/Fonts/ClientRects/GPU 等一致性噪声） |
| `--fingerprint-platform=<os>` | 伪装操作系统：`windows` / `macos` / `linux` |
| `--fingerprint-platform-version=<ver>` | 伪装操作系统版本 |
| `--fingerprint-brand=<brand>` | 伪装浏览器品牌：`Chrome` / `Edge` / `Opera` / `Vivaldi` |
| `--fingerprint-brand-version=<ver>` | 自定义浏览器版本号 |
| `--fingerprint-hardware-concurrency=<n>` | 伪装 `navigator.hardwareConcurrency` |
| `--fingerprint-screen-width=<w>` / `--fingerprint-screen-height=<h>` | 屏幕分辨率参数 |
| `--fingerprint-device-scale-factor=<d>` | 设备像素比 |
| `--timezone=<iana_tz>` | 伪装时区（如 `America/New_York`、`Asia/Tokyo`） |
| `--disable-spoofing=<list>` | 按逗号关闭特定维度伪装（如 `font,audio,canvas,clientrects,gpu`） |
| `--fingerprint-chrome-ua` | 即使未传 `--fingerprint`，也强制移除 UA 中的 `Electron/<ver>` |
| `--fingerprint-keep-electron-ua` | 强制保留原始 Electron UA（调试用） |

---

## 插件管理 CLI (`apply.py`)

```bash
# 静态校验补丁清单与 mbox 格式（无需 Chromium 源码树）
python3 plugins/fingerprint/apply.py check

# 在 gclient 根目录手动应用插件补丁（自动跳过已应用的补丁）
python3 src/electron/plugins/fingerprint/apply.py apply

# 卸载插件补丁，回滚 Chromium/V8 到仅含 Electron 官方补丁的状态
python3 src/electron/plugins/fingerprint/apply.py reset

# 解决升级冲突后，重新导出插件补丁到 plugins/fingerprint/patches/
python3 src/electron/plugins/fingerprint/apply.py export
```

---

## 未来升级 Electron 大版本指南

当你要升级到新的 Electron 分支（例如 `43-x-y` / Chromium 150）时：

1. **基于新上游分支创建开发分支**：
   ```bash
   git fetch upstream
   git checkout -b 43-x-y-fingerprint upstream/43-x-y
   ```
2. **拷贝插件目录并一键重放 Electron 最小接入补丁**：
   ```bash
   git checkout 42-x-y-fingerprint -- plugins/fingerprint .github/workflows/build-fingerprint-electron.yml
   python3 plugins/fingerprint/apply.py apply-electron --threeway
   ```
3. **同步新版本源码并测试插件补丁**：
   ```bash
   ELECTRON_USE_THREE_WAY_MERGE_FOR_PATCHES=1 gclient sync
   ```
   如果有少量 Chromium 补丁因上游源码变动产生冲突，直接在 `src/` 中解决后 `git am --continue`，再执行：
   ```bash
   python3 src/electron/plugins/fingerprint/apply.py export
   ```
   即可自动更新 `plugins/fingerprint/patches/` 中的补丁文件。
4. **验证并提交**：
   ```bash
   python3 plugins/fingerprint/apply.py check
   ```
