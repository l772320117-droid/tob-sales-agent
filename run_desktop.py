"""桌面软件独立入口（供 PyInstaller 打包与直接启动使用）。"""
import sys
from tob_agent.desktop import run_desktop

if __name__ == "__main__":
    smoke = "--smoke-test" in sys.argv
    run_desktop(smoke_test=smoke)
