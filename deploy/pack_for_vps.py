"""在本地 Windows 一键打包轻量 VPS 部署源码包 dist/tob_vps_deploy.tar.gz（自动转换 .sh 为 LF 换行，不含本机私有数据库）。"""
import io
import json
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def build_vps_tarball():
    dist_dir = ROOT / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    out_tar = dist_dir / "tob_vps_deploy.tar.gz"

    include_dirs = ["tob_agent", "rules", "skills", "samples", "deploy"]
    include_files = ["requirements.txt", "README.md"]

    with tarfile.open(out_tar, "w:gz") as tf:
        # 写入干净的 config.json（不含本机 API Key 或私人配置）
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg["llm"]["provider"] = "none"
        cfg["llm"]["model"] = ""
        cfg["llm"]["base_url"] = ""
        cfg["llm"].pop("api_key", None)
        cfg["auth"]["password"] = ""
        cfg["cloud_url"] = ""
        cfg_bytes = json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8")
        ti = tarfile.TarInfo("tob-agent/config.json")
        ti.size = len(cfg_bytes)
        tf.addfile(ti, io.BytesIO(cfg_bytes))

        for fname in include_files:
            fp = ROOT / fname
            if fp.is_file():
                tf.add(fp, arcname=f"tob-agent/{fname}")

        for dname in include_dirs:
            dp = ROOT / dname
            if not dp.is_dir():
                continue
            for fp in sorted(dp.rglob("*")):
                if not fp.is_file():
                    continue
                if "__pycache__" in fp.parts or fp.suffix in (".pyc", ".pyo"):
                    continue
                rel = fp.relative_to(ROOT).as_posix()
                arc = f"tob-agent/{rel}"
                if fp.suffix == ".sh":
                    # 强制转换为 Unix LF 换行并赋予可执行权限，防止 Linux 报 \r 错误
                    raw = fp.read_bytes().replace(b"\r\n", b"\n")
                    info = tarfile.TarInfo(arc)
                    info.size = len(raw)
                    info.mode = 0o755
                    tf.addfile(info, io.BytesIO(raw))
                else:
                    tf.add(fp, arcname=arc)

    print(f"Created VPS deploy tarball: {out_tar} ({out_tar.stat().st_size / 1024:.1f} KB)")
    return out_tar


if __name__ == "__main__":
    build_vps_tarball()
