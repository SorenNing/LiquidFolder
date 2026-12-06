# 液态文件夹（LiquidFolder）

独立文件夹背景材质插件。唯一渲染基线：**GlassSwitchDock 0.1.25 / e51729f 优化版**。
包 ID：`com.ning.glassfolder`；版本 `0.1.2`；Author / Maintainer：`Ning`。
源码仓库：`SorenNing/LiquidFolder`。原 Dock 仓库不修改。

## 原层直接替换

- 小文件夹：`SBFolderIconImageView` 的直接唯一 `MTMaterialView`。
- 大文件夹：`SBFolderBackgroundView` 的直接唯一 `MTMaterialView`。
- 只在该材质自己的 layer 子树中有界查找唯一 `CABackdropLayer`，直接把其滤镜换为文件夹专属 Theseus Clear。
- **不创建额外玻璃 UIView，不隐藏原材质，不复制动画，不另建一套几何。** 原图标、文字、触控、蒙版、位置、变换、不透明度和开合动画仍由系统原层控制。
- 系统改写目标层滤镜后按目标对象身份恢复插件滤镜；非目标层和父类实现不被接管。生命周期事件核对原生背景层换代。
- 暂时离窗、隐藏或处于动画不会注销现有替换。用户关闭、宿主销毁或真实目标层换代时清理，才恢复保存的系统配置。
- 不搜索或处理 `SBFolderControllerBackgroundView` 等全屏背景；多个候选不猜测，不硬编码私有圆角 getter。

## 0.1.2 光影强度
在保留 0.1.25 Clear 几何、阴影偏移、模糊与折射不变的前提下，对原生轮廓线/边缘光、暗边 band、可配置内环/投影强度及高光能量统一乘 1.6（+60%）。派生 shader 从未修改的 Vendor 原文件按固定锚点生成，CI 测试逐字验证只改限定点并在主机上采样验证增益；实际 metallib 的 SHA256 与参数证明随每架构构建产物交付。Clear 当前将独立投影/内环强度设为 0，因此不凭空开启；零仍为零。宽度、blur sigma、折射、形状和动画不变。数字增益不等同实机感知亮度精确提高 60%，需设备目视确认。

## 0.1.1 失效修复

0.1.0 新增的运行期断路器把任意一次临时空纹理、尺寸不匹配、编码失败或共享 command buffer 的错误都升级为进程生命周期的永久全局 OFF，导致所有文件夹效果被移除。0.1.1 删除这条路径，恢复 0.1.25 的帧级拒绝：当前帧无法编码不取消原层绑定，后续有效帧继续；已退休槽在读取纹理前就被识别，不影响其他槽。共享 command buffer 的延迟错误仅诊断，不关闭其它实例。

运行期没有按故障恢复原生材质的状态协议，没有后台恢复定时器。启动时原有的真实崩溃循环保护仍保留，不能把禁用崩溃保护当作稳定性修复。有限首因诊断在后台串行队列写到 `gf-render-state.json`，每进程每种原因只记录一次，不进行逐帧磁盘写入。

## 渲染基线和多实例

`Vendor/` 38 个原文件、原 Metal shader、光学参数、模糊规格、Gaussian 权重和 LRU 核心函数保持基线原字节/前缀归一一致。Pass 1–4 半分辨率模糊，最终折射和边缘在原生分辨率处理。没有截图采样或常驻帧轮询。Vendor 内未使用的 Swift 辅助文件仅作为原归档保留，不编译或运行。

512 并发槽、每槽 light/dark × v0/v1，共2048个固定atom；独立命名和几何通知，不与Dock或Clock共享状态。槽随绑定生命周期回收；HOST测试可验证分配器100000次回收，但不能据此宣称跨进程合成器时序已经实机验证。

## 开关

CFPreferences域 `com.ning.glassfolder`，Boolean `Enabled` 缺省 true，变更通知 `com.ning.glassfolder/changed`。没有新增设置面板、图标或调节项。

## 检查与构建

```sh
python3 tools/audit-baseline.py --zip <精确0.1.25源码ZIP> --origin <原字节展开目录>
python3 tools/check-local.py
python3 tests/test_backend_lifecycle.py
python3 tests/test_frontend_lifecycle.py
```

本地 Linux 仅做源码、HOST便携C++执行和arm64/arm64e纯语法；Foundation/QuartzCore/Metal生产提取夹具在macOS上执行，不能把替身层级测试当作真实SpringBoard/GPU验收。

构建只走 `.github/workflows/build-manual.yml` 的人工 `workflow_dispatch`：源码先同步main并逐blob核同，再消耗用户当次明确许可。单次dispatch含rootless-arm64/RootHide-arm64e两个matrix job，拒绝rerun，不自动重试。原生Apple clang编译Metal/dylib、strict codesign及验包通过才能交付；不靠改包架构标签冒充arm64e。

未授权不安装、注入、重启或上源。首次安装或后端更新需用户手动重启用户空间才能载入新backboardd代码。真实文件夹层级、视觉、开合和长期稳定性仍需设备实测，不以CI绿灯替代。

## 许可

包作者仅显示Ning；第三方原始版权和许可证保持：Theseus LICENSE/NOTICE及RootHide许可未删改，见`NOTICE`、`Vendor/`和`packaging/`。基线未含根LICENSE，本工程不虚构上游许可或重新授予权利。基线逐字节证据及必要适配差异见`evidence/baseline.json`与`.diff`。
