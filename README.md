# 三国杀钓鱼助手-乱来版 (SGSFishing)

三国杀「阿超钓鱼」Windows 模拟器辅助工具，基于 **Python + OpenCV + WebView2**。

> 程序免费分享学习使用，请在下载后 24 小时内删除，切勿商用盈利。

---

## 目录结构

```text
SGSFishing/
└── windows/    # Windows PC 版（V1.3.0）：多模拟器直采、桌面仪表盘和打包脚本
```

---

## Windows 电脑版 (`windows/`)

### 核心特性
- **多后端极速采集（自动择优）**：
  1. **MuMu 原生共享内存直采 (`mumu_ipc`)**：直读 MuMu 12 / Nx 显存，单帧 ~1ms、无 H.264 压缩色偏、极低 CPU、支持最小化；
  2. **通用窗口直采 (`window`)**：Win32 `PrintWindow` 兼容雷电 / 蓝叠 / 夜神 / 逍遥 / 手游助手等主流模拟器；
  3. **scrcpy 视频流兜底 (`scrcpy`)**：限宽 800 + 2.5Mbps 减负，适配真机与云手机。
- **视觉提竿（2 帧定时预测）**：宽域自动定位量条，瞄准中间红心「完美刺鱼（-20%）」，双向跟踪 + 低帧率毫秒级定时开火。
- **预测式张力控制 + 自动调参**：在线估计单次点击增益、衰减率与链路延迟，每竿结束后自动微调张力上限并持久化。
- **全流程自动化**：抛竿 → 完美提竿 → 遛鱼 → 左右摆竿 → 爆发/终结 → 8 键斩杀 → 结算与鱼饵用完自动切换。
- **现代化桌面界面**：`pywebview` + WebView2 仪表盘（实时画面叠框、张力仪表、老旧设备省电模式、一键导出诊断包）。

### 运行与打包
```powershell
# 在项目根目录执行
uv venv --python 3.12 .venv
uv pip install -r windows\requirements.txt

# 启动桌面版
.\.venv\Scripts\python.exe .\windows\app.py

# 运行 102 项离线自检
.\.venv\Scripts\python.exe .\windows\tools\selftest.py

# PyArmor 混淆 + PyInstaller 单文件打包（可选）
.\windows\build.bat
```

---

## 免责声明

本项目仅供学习计算机视觉（OpenCV）、UI 自动化与控制算法研究使用，严禁用于任何商业盈利或违规用途，使用本工具产生的一切后果由使用者自行承担。

## License

[MIT](LICENSE)
