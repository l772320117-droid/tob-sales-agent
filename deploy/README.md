# Linux / VPS 云端部署指南

本项目除了在本地电脑以命令行、Web 页面或独立桌面窗口运行外，还支持一键部署到 Linux 云服务器（Ubuntu / Debian，1 核 1 GB 内存即可流畅运行），实现**手机 + 多台电脑实时同步客户会话与知识库**。

## 1. 在本地生成轻量部署源码包

在项目根目录执行：

```bash
python deploy/pack_for_vps.py
```

脚本会自动生成 `dist/tob_vps_deploy.tar.gz`（自动将 `.sh` 脚本转为 Unix `LF` 换行，并剔除本机私有 `data/tob.db` 数据库、API Key 与密码）。

将生成的 `dist/tob_vps_deploy.tar.gz` 上传至服务器（如 `/root/` 目录）并解压：

```bash
tar -xzf /root/tob_vps_deploy.tar.gz -C /root/
```

---

## 2. 选择接入模式一键安装

`deploy/install_vps.sh` 会自动完成：Swap 虚拟内存检查、Python 虚拟环境构建、`systemd` 守护进程配置（开机自启）、访问密码保护与每日 SQLite 自动备份。

### 模式 A：Cloudflare Tunnel 零端口冲突模式（推荐）

如果服务器上 `80` / `443` 端口已被 Nginx 或其他服务占用，或者不希望暴露服务器公网 IP：

1. 登录 [Cloudflare Zero Trust 控制台](https://one.dash.cloudflare.com/) → **Networks → Tunnels → Create a tunnel**（选择 `Cloudflared`），复制生成的 `eyJ...` Tunnel Token。
2. 在隧道的 **Public Hostname** 中，将你的子域名（例如 `tob.example.com`）指向 `HTTP` → `127.0.0.1:8000`。
3. 在服务器上运行：

```bash
sudo bash /root/tob-agent/deploy/install_vps.sh \
  --tunnel-token <你的Cloudflare_Tunnel_Token> \
  --password <设置你的Web访问密码>
```

### 模式 B：Caddy 自动申请 HTTPS 证书模式（独立服务器）

如果服务器的 `80` / `443` 端口空闲，且域名 DNS `A` 记录已解析到服务器公网 IP：

```bash
sudo bash /root/tob-agent/deploy/install_vps.sh \
  --domain tob.example.com \
  --password <设置你的Web访问密码>
```

---

## 3. 桌面端连接云端（可选）

部署完成后，手机或电脑浏览器直接打开 `https://tob.example.com` 输入访问密码即可使用。

如果希望双击本地桌面版窗口也直接连接云端实例（实现手机与电脑无缝同步），在本地 `config.json` 中填入：

```json
{
  "cloud_url": "https://tob.example.com"
}
```
