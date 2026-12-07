"""一键构建桌面软件（双形态）：
1. 本机轻量桌面启动器：根目录 ToB销售Agent.exe（~16KB，改代码/规则实时生效）+ 桌面快捷方式「ToB 销售 Agent.lnk」
2. 免安装独立绿色版：dist/ToB销售Agent_绿色版/ToB销售Agent.exe（自带 Python 环境，可拷贝给任意 Windows 电脑双击使用）+ .zip 压缩包
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
from build_icon import build_ico  # noqa: E402

LAUNCHER_CS = r"""
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

class Program {
    [STAThread]
    static int Main(string[] args) {
        string appDir = AppDomain.CurrentDomain.BaseDirectory;
        bool smoke = false;
        foreach (string a in args) {
            if (a == "--smoke-test") smoke = true;
        }

        string pyExe = smoke ? "python.exe" : "pythonw.exe";
        string hintFile = Path.Combine(appDir, "assets", "python_home.txt");
        string candidate = null;
        if (File.Exists(hintFile)) {
            string home = File.ReadAllText(hintFile).Trim();
            string p = Path.Combine(home, pyExe);
            if (File.Exists(p)) candidate = p;
        }
        if (candidate == null) candidate = pyExe;

        string joinedArgs = "-m tob_agent desktop";
        foreach (string a in args) {
            joinedArgs += " \"" + a.Replace("\"", "\\\"") + "\"";
        }

        try {
            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = candidate;
            psi.Arguments = joinedArgs;
            psi.WorkingDirectory = appDir;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            if (smoke) {
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = true;
            }
            Process p = Process.Start(psi);
            if (smoke && p != null) {
                string stdout = p.StandardOutput.ReadToEnd();
                string stderr = p.StandardError.ReadToEnd();
                p.WaitForExit();
                Console.Write(stdout);
                if (!string.IsNullOrEmpty(stderr)) Console.Error.Write(stderr);
                return p.ExitCode;
            }
            return 0;
        } catch (Exception ex) {
            if (!smoke) {
                MessageBox.Show(
                    "启动 ToB 销售 Agent 失败：\n" + ex.Message + "\n\n请确认本机已安装 Python，或直接使用 dist\\ToB销售Agent_绿色版\\ToB销售Agent.exe。",
                    "ToB 销售 Agent",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            } else {
                Console.Error.WriteLine(ex.ToString());
            }
            return 1;
        }
    }
}
"""

PORTABLE_README = """==================================================
  ToB 销售 Agent · 免安装绿色桌面版（Windows 64位）
==================================================

【如何打开】
直接双击本文件夹中的「ToB销售Agent.exe」即可打开独立桌面窗口（无需安装 Python）。
关闭软件窗口后，本地后台服务会自动安全退出。

【数据与导出保存在哪里】
- 客户档案、对话记录、习惯统计与大模型配置：保存在本目录的 data\\tob.db（仅存本机，不上传云端）
- 导出的客户画像 Word、对话纪要 Word、蒸馏出的 Skill 压缩包：保存在本目录的 exports\\

【如何自定义产品库、话术与行业规则】
1. 产品库 / 库存 / 报价表、术语表、话术风格指南：
   打开软件 → 左下角「⚙ 设置」→「📚 知识库」直接上传文件（同名覆盖即更新库存与报价）。
2. 大模型配置（DeepSeek / 通义千问 / OpenAI / Gemini / Claude）：
   打开软件 → 左下角「⚙ 设置」→「🤖 大模型」选择预设并填入 API Key 保存即可。
3. 阶段规则与 7 大销售 Skills：
   可直接编辑本目录下的 rules\\*.json 与 skills\\*\\SKILL.md，重启软件即生效。
"""


def build_lightweight_launcher(ico_path):
    csc_candidates = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe",
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework" / "v4.0.30319" / "csc.exe",
    ]
    csc = next((p for p in csc_candidates if p.is_file()), None)
    if not csc:
        raise RuntimeError("未找到 Windows 内置 C# 编译器 csc.exe")

    py_home = Path(sys.executable).resolve().parent
    (ROOT / "assets").mkdir(parents=True, exist_ok=True)
    (ROOT / "assets" / "python_home.txt").write_text(str(py_home), encoding="utf-8")

    out_exe = ROOT / "ToB销售Agent.exe"
    with tempfile.TemporaryDirectory() as td:
        cs_file = Path(td) / "Launcher.cs"
        cs_file.write_text(LAUNCHER_CS, encoding="utf-8-sig")
        cmd = [
            str(csc),
            "/nologo",
            "/target:winexe",
            f"/out:{out_exe}",
            f"/win32icon:{ico_path}",
            "/r:System.Windows.Forms.dll",
            str(cs_file),
        ]
        subprocess.run(cmd, check=True)
    print(f"[1/4] 已生成本机轻量桌面启动器: {out_exe} ({out_exe.stat().st_size:,} bytes)")
    return out_exe


def create_desktop_shortcut(target_exe, ico_path):
    ps_script = f"""
$desktop = [Environment]::GetFolderPath('Desktop')
$lnkPath = Join-Path $desktop 'ToB 销售 Agent.lnk'
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut($lnkPath)
$s.TargetPath = '{target_exe}'
$s.WorkingDirectory = '{ROOT}'
$s.IconLocation = '{ico_path},0'
$s.Description = 'ToB 销售 Agent 桌面版'
$s.Save()
Write-Output $lnkPath
"""
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, text=True, check=True)
    lnk = res.stdout.strip().splitlines()[-1]
    print(f"[2/4] 已在电脑桌面创建快捷方式: {lnk}")
    return lnk


def build_portable_bundle(ico_path):
    dist_root = ROOT / "dist"
    build_root = ROOT / "build"
    portable_name = "ToB销售Agent_绿色版"
    target_dir = dist_root / portable_name
    if target_dir.exists():
        shutil.rmtree(target_dir)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--noconsole",
        "--onedir",
        "--name", "ToB销售Agent",
        "--icon", str(ico_path),
        "--distpath", str(dist_root),
        "--workpath", str(build_root),
        "--specpath", str(build_root),
        "--collect-submodules", "tob_agent",
        "--hidden-import", "openpyxl",
        "--hidden-import", "pypdf",
        "--hidden-import", "docx",
        "--add-data", f"{ROOT / 'tob_agent' / 'web' / 'static'};tob_agent/web/static",
        str(ROOT / "run_desktop.py"),
    ]
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    raw_dir = dist_root / "ToB销售Agent"
    raw_dir.rename(target_dir)

    # 拷贝外部可编辑的配置、规则、Skills 和初始示例数据（不拷贝本机私有的 data/tob.db）
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    cfg["llm"]["provider"] = "none"
    cfg["llm"]["model"] = ""
    cfg["llm"]["base_url"] = ""
    cfg["llm"].pop("api_key", None)
    (target_dir / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    for folder in ("rules", "skills", "samples"):
        shutil.copytree(ROOT / folder, target_dir / folder)
    if (ROOT / "LICENSE").is_file():
        shutil.copy2(ROOT / "LICENSE", target_dir / "LICENSE")
    (target_dir / "使用说明.txt").write_text(PORTABLE_README.strip() + "\n", encoding="utf-8")

    exe_path = target_dir / "ToB销售Agent.exe"
    print(f"[3/4] 已打包免安装独立绿色版目录: {target_dir}")

    zip_path = dist_root / f"{portable_name}_Windows64.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(target_dir.rglob("*")):
            if file.is_file():
                arc = f"{portable_name}/{file.relative_to(target_dir).as_posix()}"
                zf.write(file, arc)
    print(f"[4/4] 已生成可分发压缩包: {zip_path} ({zip_path.stat().st_size / 1024 / 1024:.1f} MB)")
    return exe_path, zip_path


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    ico = build_ico(ROOT / "assets" / "app.ico")
    print(f"[0/4] 已生成多尺寸应用图标: {ico}")
    launcher_exe = build_lightweight_launcher(ico)
    create_desktop_shortcut(launcher_exe, ico)
    build_portable_bundle(ico)
    print("BUILD_ALL_DONE")
