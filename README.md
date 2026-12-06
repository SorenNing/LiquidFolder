# 液态文件夹（GlassFolder）

独立文件夹背景材质工程。唯一基线：**GlassSwitchDock 0.1.25 / e51729f 优化版**。
包 ID：`com.ning.glassfolder`。Author：`Ning&Vadim Drobinin&Hung Phan`；Maintainer：`Ning`。

## 当前交付边界

源码适配与本地检查，不等于真机可用性认证。用户已确认独立 public 仓库 **SorenNing/LiquidFolder**，插件显示名精确为“液态文件夹”。已授予一次双架构构建许可；必须先完成 main 同步和逐 blob 核同，再触发一次 manual workflow_dispatch，执行结果见单独构建报告与校验附件。严禁自动 retry/rerun、安装、注入、重启、上源。原 Dock 仓库不参与本工程。

## 作用范围

- 小文件夹：`SBFolderIconImageView` 的**直接、唯一** `MTMaterialView`。
- 打开后的大文件夹：`SBFolderBackgroundView` 的**直接、唯一** `MTMaterialView`。
- 不递归搜材质，不处理 `SBFolderControllerBackgroundView` 全屏背景，不修改图标网格、文字、触控区域。
- 仅钩住上述两个类的标准 UIView 布局、窗口、trait 生命周期方法。先为目标类建立自有 method，再修改自有 IMP；不修改父 UIView IMP。每类只安装一次，并校验函数签名。
- 材质找不到、多个匹配、不可见、无可确认标准圆角、带 layer mask、非仿射变换、特殊 layer 时基或不支持的材质动画，均恢复原生；不猜私有圆角 getter、不以硬编码圆角掩盖覆盖不足。

参考私有头文件报告为 MinOS/SDK 27.3，仅保存在 `docs/`，不参与编译；不能由此宣称任何 iOS 版本已适配。

## 运行时设计与边界

保持基线 Theseus 光学 shader 和参数生成不变：按基线阈值半分辨率 Gaussian blur，最终在原生分辨率使用源纹理完成折射与边缘；原版 LRU、权重缓存、notify_check、几何脏检查保留。Vendor 包含未使用的 Swift 捕获辅助源码作为原版归档，但构建仅编译 `src/*.mm`、`backboard/*.mm` 及原版 Metal shader；不链接或运行 Swift 捕获路径。

### 多实例与生命周期

512 个有界并发槽，每槽 light/dark × v0/v1，共 2048 个固定名称 CA atoms。它们是**有界的进程级路由表**，不是逐次创建无限增长的 atom。后台通知 token 按槽懒注册，最多 512 个；没有按帧 IPC 广播和新增常驻轮询。每个实例有独立 backdrop 分组、几何状态、滤镜名与绑定。

不再使用单调、永不回收的实例编号。失效/不可见/关闭时解除关联，恢复原材质，移除滤镜与 glass；绑定销毁后在移除事务完成、回到主线程后回收槽。容量耗尽或仍等待旧事务完成时保留原生，不抢占他人槽。便携测试验证分配器可经历 100000 次回收生命周期；UIKit/CoreAnimation 事务与跨进程 compositor 的最终消费时序仍须真机验证，不能把宿主测试当成该时序的证明。

### 动画

同一父视图下复制 bounds、position、transform、cornerRadius **和 opacity** 动画，复制 alpha，并去除过期动画。只接受标准 property animation、明确大于零的绝对 beginTime，以及两个 sibling 可共享的正常 layer 时基；无法确认时恢复原生，避免每次 layout 把动画从零重启。只镜像视觉与时序，复制后清除动画 delegate，避免镜像取消或结束触发系统转场回调。祖先的开合缩放/裁剪同时作用于原材质位置和 glass。没有新增 display link 或 timer，材质自己发生变化但不引发目标生命周期回调的情况仍需实机观察。

### 故障恢复

未知 ready 状态拒绝启用。后台源/目标纹理、设备/尺寸/用途、命令缓冲、编码器或管线失败时，通过一次性故障通知把 ready 置零，SpringBoard 在主线程恢复所有已见原生材质；GPU completion error 也触发同样断路。四个 blur encoder 的失败现在会返回给上层，而非静默继续。失效的已退休槽不被当作渲染器故障。

这是异步恢复，**不能保证故障当帧仍有完整原生背景**；backboardd 崩溃/通知失效、极端动画与复用竞争是实机验收项。为保守起见一次故障停止本进程会话的定制材质，而非无限重试。基线初始化延时等待最多 40 次，无永久注册轮询。

## 唯一必要总开关

通过 CFPreferences 读取域 `com.ning.glassfolder` 的 Boolean `Enabled`，缺省 true；变更通知 `com.ning.glassfolder/changed`。没有新增设置面板、图标、其他调节或功能。禁用时恢复原材质并回收绑定。此处只定义接口，本次不执行设备写配置命令。

## 本地检查（不构建 iOS）

```sh
python3 tools/audit-baseline.py --zip <精确基线ZIP> --origin <原字节展开目录>
python3 tools/check-local.py
```

检查总入口只做源码 AST/结构回归、共享 C 头前置声明检查、arm64/arm64e 的 Clang `-fsyntax-only`，以及明确许可的**宿主便携 C++ 单测编译/执行**。它不调用手动构建脚本、Metal、链接器、打包器或 workflow。纯语法检查使用声明用的零长度 metallib 占位头，不能证明真实 metallib、链接或设备 ABI 已通过。详见 `evidence/`。

## 后续唯一一次人工构建

用户已确认 ASCII 仓库名 **SorenNing/LiquidFolder**。main 以 `[skip ci]` 提交，并逐 blob、逐路径、mode、tree 核同后，方能消耗已授予的一次双方案许可。`.github/workflows/build-manual.yml` 只有 `workflow_dispatch`，无 push/PR 触发；要求同步后的完整 commit，拒绝 `run_attempt != 1`。同一次 dispatch 包含 rootless/roothide 两个 matrix job，fail-fast=false，无自动重试。

`tools/build-manual.py` 仅供该授权执行：原生 Xcode Apple clang，arm64 普通 rootless 与真正 arm64e RootHide；后者链接保留的真实 `libroothide` 接口并声明运行时依赖，不靠改包标签冒充 arm64e。输出只留本地/Actions artifact，不安装、不注入、不 respring、不上源。`tools/verify-package.py` 检查严格 codesign、真实 cpusubtype、依赖、注入 filter、包路径、作者、压缩结构及每个 payload hash。

工作流与脚本当前只是经语法/结构审查的源码，尚未执行；macos-latest 上的工具链、原生链接、签名和双包结果仍未验证。构建失败不得自行 rerun；可以修源码同步，但需另获新构建许可。

## 许可与基线证据

Vendor 全部原字节保留，包括 Theseus LICENSE/NOTICE；RootHide 链接声明、头与许可来自同一精确基线。基线未含根 LICENSE，本工程不虚构上游许可或重新授予其权利。详见 `NOTICE`、`docs/ORIGIN.json`、`evidence/baseline.json` 和前缀归一 `.diff` 文件。shader 未修改；光学参数/模糊规格/权重及 LRU 函数有独立哈希证据。
