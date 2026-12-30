# 星奕辅导 · V1.1.0 家庭版（StarPlus V1.1.0 HomeEdition）导览

**StarPlus V1.1.0 HomeEdition（家庭版）** 是以本仓库 `main` 分支（V1.0 开发版）为基础演进的多端发行分支，面向 K12 家庭日常学习场景，支持 **Windows 桌面端、Android 独立客户端与 Web/H5** 三端形态。

> 🔗 **源码分支**：[`v1.1.0-home-edition`](https://github.com/JackyHuo1982/StarPlus/tree/v1.1.0-home-edition)（同属本 `StarPlus` 主仓库，顶部左上角分支下拉框亦可直接切换）  
> 📦 **安装包下载**：[GitHub Releases · `v1.1.0-catalog.4`](https://github.com/JackyHuo1982/StarPlus/releases/tag/v1.1.0-catalog.4)（含 Windows 完整安装包、增量升级包与 Android 独立 APK）

---

## 一、与 V1.0 开发版（`main` 分支）的核心区别

| 维度 | V1.0 开发版（`main` 分支） | V1.1.0 家庭版（`v1.1.0-home-edition` 分支） |
| :--- | :--- | :--- |
| **定位** | 开发者友好的全栈开源开发基线与 Windows 桌面版 | 面向家庭日常使用的跨端发行版（Windows + Android + Web/H5） |
| **终端形态** | Windows 桌面端 + 局域网手机/平板浏览器 | Windows 家庭版安装包 + **Android 独立 APK** + 手机扫码传图配对 |
| **核心增强特性** | 拍照分步精讲、SymPy 验算、3D 考点星云、3D 知识星河、星港题库与刷题舱 | 在 V1.0 基础上新增：**整卷识题与多小问拆分、手机拍题转电脑学习、分步解锁问题树、教师语音朗读（TTS）与可回滚升级包** |
| **公共教学库** | 14,320 公共题 · 3,767 考点 · 12,100 知识节点（`v1.0.0` 种子） | 14,272 公共题 · 3,767 考点 · 12,100 知识节点（首次安装内置） |
| **开源协议** | 源代码 **Apache-2.0**；第三方教学数据限非商业使用 | 源代码 **Apache-2.0**；第三方教学数据限非商业使用 |

---

## 二、快速直达入口

- **直接下载安装包（免配置环境）**：
  - 前往 [Releases (`v1.1.0-catalog.4`)](https://github.com/JackyHuo1982/StarPlus/releases/tag/v1.1.0-catalog.4) 下载：
    - `StarPlus-V1.1.0-HomeEdition-Installer-x64.exe`（Windows 家庭版全新完整安装）
    - `StarPlus-V1.1.0-HomeEdition-Update-x64.exe`（Windows 家庭版增量升级包）
    - `StarPlus-V1.1.0-HomeEdition-Android.apk`（Android 独立客户端）
- **浏览家庭版完整源码与文档**：
  - [家庭版分支首页 (`v1.1.0-home-edition`)](https://github.com/JackyHuo1982/StarPlus/tree/v1.1.0-home-edition)
  - [安装与升级指南](https://github.com/JackyHuo1982/StarPlus/blob/v1.1.0-home-edition/site/guide/install.md)
  - [功能全景与使用手册](https://github.com/JackyHuo1982/StarPlus/blob/v1.1.0-home-edition/site/guide/features.md)
  - [16 张系统架构图](https://github.com/JackyHuo1982/StarPlus/blob/v1.1.0-home-edition/site/architecture/index.md)
  - [隐私说明与授权范围](https://github.com/JackyHuo1982/StarPlus/blob/v1.1.0-home-edition/LICENSING.md)

---

## 三、本地检出家庭版分支（开发者）

```bash
git clone -b v1.1.0-home-edition https://github.com/JackyHuo1982/StarPlus.git
```

或已在当前仓库内直接切换分支：

```bash
git fetch origin v1.1.0-home-edition
git checkout v1.1.0-home-edition
```
