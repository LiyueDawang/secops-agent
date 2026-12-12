# lab：Wazuh 靶场与数据采集

目标：用 3 台虚拟机产生**真实告警**，攒出 `alerts.jsonl` + 50 条人工标注，
给分诊图当回归基线。

不是搭机房，全部跑在你 Windows 主机的 VMware 里；也不碰任何客户数据。

---

## 1. 拓扑（VMware host-only）

在 VMware「虚拟网络编辑器」里建一个 host-only 网段 `192.168.56.0/24`，所有 VM 都接它。

| 主机 | IP | 配置 | 角色 |
|---|---|---|---|
| `wazuh-manager` | 192.168.56.10 | Ubuntu 24.04，4C/8G/60G | Wazuh 全家桶 |
| `web-01` | 192.168.56.11 | Ubuntu 24.04，2C/2G | 被控机 A（SSH / Web / FIM） |
| `db-01` | 192.168.56.12 | Ubuntu 24.04，2C/2G | 被控机 B（FIM） |
| `pc-07` | 192.168.56.13 | Windows 10/11，2C/4G | 被控机 C（登录失败） |
| `kali` | 192.168.56.50 | Kali，2C/2G | 攻击机（可选，有 Linux 也行） |

> **agent 名字必须是 `web-01` / `db-01` / `pc-07`**，
> 否则 `src/secops/tooling/builtin.py` 里的资产富化会返回 unknown。

每台装完先打快照，后面打坏了直接回滚。

---

## 2. 起 Wazuh

三条路，按“想不想碰虚拟机”选。

### 路线 C：纯 Docker（推荐；不需要虚拟机）

只起 3 个容器：manager + web-01 + attacker，不装 indexer/dashboard。
见 [docker/README.md](docker/README.md)：

```powershell
cd lab\docker
.\up.ps1
.\round.ps1
```

实测覆盖 SSH 暴破、单次失败、PAM 失败、FIM、SCA 合规项、登录成功；
Web 扫描和 Windows 4625 暂不覆盖。

### 路线 A：OVA（最省事，但要虚拟机）

1. 按官方文档下载 4.x 的 OVA：
   <https://documentation.wazuh.com/current/deployment-options/virtual-machine/virtual-machine.html>
2. VMware 导入，网卡改成 host-only，开机后把 IP 设成 `192.168.56.10`。
3. 浏览器开 `https://192.168.56.10`，默认 `admin / admin`。

### 路线 B：Docker（在 wazuh-manager 这台 Ubuntu 里）

```bash
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git
sudo usermod -aG docker "$USER"   # 重新登录生效

# 把本仓库的 lab/wazuh/setup.sh 拷进 VM，或直接在 VM 里 clone 本仓库
bash lab/wazuh/setup.sh
```

脚本干三件事：拉官方 `wazuh-docker` 的 `single-node`、生成 indexer 证书、`docker compose up -d`。
GitHub 慢就加镜像：

```bash
GITHUB_MIRROR=https://ghfast.top bash lab/wazuh/setup.sh
```

起来后访问 `https://192.168.56.10`，`admin / admin`。**第一件事是改默认密码。**

---

## 3. 装 agent

在 dashboard：**Agents management → Summary → Deploy new agent**，按目标系统选包，
manager address 填 `192.168.56.10`，名字分别填 `web-01` / `db-01` / `pc-07`。

Ubuntu（deb 安装时用环境变量指定名字）：

```bash
sudo WAZUH_MANAGER='192.168.56.10' WAZUH_AGENT_NAME='web-01' \
  apt install -y ./wazuh-agent_*.deb
sudo systemctl enable --now wazuh-agent
```

Windows（管理员 PowerShell）：

```powershell
msiexec.exe /i wazuh-agent.msi /q WAZUH_MANAGER="192.168.56.10" WAZUH_AGENT_NAME="pc-07"
Start-Service WazuhSvc
```

三台都 `Active` 之后再进行下一步。

---

## 4. 加采集配置

把 snippet 合并进各 agent 的 `ossec.conf`（不是覆盖，是加到 `<ossec_config>` 里面）：

- Ubuntu：`lab/agent/ubuntu-ossec.conf.snippet` → `/var/ossec/etc/ossec.conf`
- Windows：`lab/agent/windows-ossec.conf.snippet` → `C:\Program Files (x86)\ossec-agent\ossec.conf`

改完重启：

```bash
sudo systemctl restart wazuh-agent          # Ubuntu
Restart-Service WazuhSvc                    # Windows（管理员）
```

Windows 还要开登录审核，否则没有 4625：

```powershell
auditpol /set /subcategory:"Logon" /failure:enable
```

---

## 5. 打攻击（只在 192.168.56.0/24 内）

脚本自带内网校验，打公网 IP 会直接拒绝。

| 在哪跑 | 命令 | 预期告警 |
|---|---|---|
| Kali | `bash lab/attacks/ssh_bruteforce.sh 192.168.56.11 root 30` | sshd 认证失败 / 暴力破解（5710/5712） |
| web-01 或 db-01 | `bash lab/attacks/fim_tamper.sh` | syscheck 文件修改（550/553/554） |
| Kali | `bash lab/attacks/port_scan.sh 192.168.56.11` | 可能**不告警**，这是有用的负样本 |
| Kali | `bash lab/attacks/web_scan.sh 192.168.56.11` | web/accesslog 规则组（需目标有 HTTP 服务） |
| pc-07 | `powershell -ExecutionPolicy Bypass -File lab\attacks\windows_failed_logon.ps1` | 4625 登录失败 |

每轮打完等 30–90 秒，在 dashboard 的 Threat Hunting 里确认告警进来了。
建议每天固定打 2–3 轮，连续跑两周，让告警有“分布”而不是一条条孤例。

---

## 6. 采集

采集器在 `src/secops/ingest/`，只依赖标准库。

### 方式 A：在 wazuh-manager 上跑（推荐）

Ubuntu 自带 python3。把本仓库同步到 `/opt/secops-agent`，然后：

```bash
cd /opt/secops-agent
PYTHONPATH=src python3 -m secops.ingest.cli \
  --source file \
  --input /var/ossec/logs/alerts/alerts.json \
  --out lab/dataset/alerts.jsonl \
  --raw-out lab/dataset/raw.jsonl \
  --state lab/dataset/state.json
```

crontab 每 10 分钟一次：

```cron
*/10 * * * * cd /opt/secops-agent && PYTHONPATH=src /usr/bin/python3 -m secops.ingest.cli \
  --source file --input /var/ossec/logs/alerts/alerts.json \
  --out lab/dataset/alerts.jsonl --raw-out lab/dataset/raw.jsonl \
  --state lab/dataset/state.json >> /var/log/secops-collector.log 2>&1
```

### 方式 B：在 Windows 上跑（把 alerts.json 拷回来）

```powershell
.\.venv\Scripts\python.exe -m secops.ingest.cli `
  --source file --input .\data\alerts.json `
  --out lab\dataset\alerts.jsonl --raw-out lab\dataset\raw.jsonl `
  --state lab\dataset\state.json
```

### 方式 C：直接拉 indexer

```powershell
.\.venv\Scripts\python.exe -m secops.ingest.cli `
  --source indexer --url https://192.168.56.10:9200 `
  --user admin --password '<你的密码>' --index 'wazuh-alerts-*' --insecure
```

采集是增量的：file 模式记字节偏移，indexer 模式按告警 id 去重。

---

## 7. 标注（50 条就够起步）

`dataset/alerts.jsonl` 每行一条归一化后的告警，`wazuh.alert_id` 是唯一键。

在 `dataset/labels.jsonl` 里一行一条：

```json
{"wazuh_alert_id":"1701907262.123456","case_id":"INC-WEB01-SSH-001","is_true_positive":true,"severity":"high","expected_action":"block_ip","attack":"ssh_bruteforce","notes":"hydra 30 次"}
```

字段约定：

| 字段 | 取值 | 说明 |
|---|---|---|
| `is_true_positive` | true / false | 是否真实攻击 |
| `severity` | low / medium / high / critical | 你作为分析师的判断，不是 Wazuh 的 level |
| `expected_action` | close / investigate / block_ip / isolate_host | 期望系统给出的动作（隔离只用于已确认失陷） |
| `attack` | ssh_bruteforce / fim_tamper / web_scan / port_scan_internal / failed_logon | 对应归一化后的 rule |

标注技巧：攻击是你自己打的，**攻击时间窗内**的告警基本可判 TP；
其余时间段的同类告警多半是误报或环境噪音——这正是最有价值的负样本。

---

## 8. 回放：让真实告警走一遍分诊

```powershell
.\.venv\Scripts\python.exe -m secops.ingest.replay `
  --input lab\dataset\alerts.jsonl `
  --store data\replay.db --checkpoints data\replay-ckpt.db `
  --auto-approve
```

- `--auto-approve` 只用于靶场：高危告警直接批准，用来验证吞吐和审计；
- 去掉它，高危案件会停在 `awaiting_approval`，正好用来练审批工作台；
- 重复跑会按 `case_id` 跳过已处理案件。

回放会写逐条预测，接着和标注对齐算指标：

```powershell
.\.venv\Scripts\python.exe -m secops.eval.cli `
  --labels lab\dataset\labels.jsonl `
  --predictions data\predictions.jsonl `
  --json-out data\eval-$(Get-Date -Format yyyyMMdd).json
```

看四个数：`coverage`（标注有没有都跑到）、`precision/recall`（判得准不准）、
`severity_exact`（严重度）、`action_accuracy`（处置动作）。任何一个掉了，都别继续往下做。

---

## 9. 什么算搭好了（验收）

- [ ] dashboard 上 3 台 agent 都是 Active
- [ ] `alerts.jsonl` ≥ 100 条，覆盖至少 4 种 `rule`
- [ ] `labels.jsonl` ≥ 50 条，TP/FP 都有（别全是 TP）
- [ ] replay 跑通，输出里 `audit_ok: true`

---

## 10. 排错

| 现象 | 先看什么 |
|---|---|
| agent 不连 | `systemctl status wazuh-agent`、`/var/ossec/logs/ossec.log`、1514/1515 是否放行 |
| 没告警 | `alerts.json` 是否在长；规则 level 是否够；`/var/log/auth.log` 权限 |
| Windows 没 4625 | `auditpol /get /subcategory:"Logon"` 是否 Failure |
| 采集重复 | 删 `state.json` 会从头读；正常增量不要删 |
| 时间对不上 | 所有 VM 开 NTP，`timedatectl` / `w32tm /resync` |

---

## 11. 安全卫生

- 所有 VM 只接 **host-only**，不要桥接、不要端口映射到公网；
- Wazuh 默认密码必须改；
- 攻击脚本只允许内网地址（脚本里已做校验），不要改掉这个校验；
- 每台 VM 打完快照；实验数据只留在 `lab/dataset/`，不要提交。
