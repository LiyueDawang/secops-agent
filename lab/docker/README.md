# 容器版实验环境（不需要虚拟机）

用 3 个容器代替一堆 VM：

| 容器 | 来源 | 作用 |
|---|---|---|
| `wazuh-manager` | 官方 `wazuh/wazuh-manager:4.14.11` | Wazuh manager，只写 `alerts.json`（不装 indexer/dashboard） |
| `web-01` | `agent.Dockerfile` | Ubuntu 22.04 + sshd + wazuh-agent，被攻击的靶机 |
| `attacker` | `attacker.Dockerfile` | Ubuntu + sshpass，发起爆破和正常登录 |

实测占用约 1.5–2 GB 内存。

## 前置

- Docker Desktop 已启动（Linux containers）；
- 空闲内存 ≥ 2 GB；
- 首次要拉 manager 镜像（约 2.9 GB，镜像源可能很慢）和约 13MB 的 agent deb。

## 起来

```powershell
cd lab\docker
.\up.ps1
```

`up.ps1` 会：

1. 本地没有 `wazuh-lab-manager:4.14.11` 就从 `docker.1ms.run` 拉取并打标签；
2. 没有 agent deb 就下载；
3. `docker compose up -d --build`；
4. 等到 `web-01` 出现在 manager 的 agent 列表里。

## 打一轮 + 采集

```powershell
.\round.ps1
```

1. 从 attacker 对 `web-01` 做 20 次失败 SSH 登录；
2. 用 `lab` 账号正常登录 3 次（良性噪音）；
3. 在 `web-01` 里改 `/etc/hosts`（FIM）；
4. 等 25 秒，增量采集到 `lab/dataset/alerts.jsonl`；
5. 如果 `lab/dataset/labels.jsonl` 有标注，顺便跑 replay + eval。

## 覆盖范围（2026-12-07 实测）

| 归一化后的 rule | Wazuh 规则 | 是否覆盖 |
|---|---|---|
| `ssh_bruteforce` | 5763 聚合成暴破 | ✅ |
| `ssh_auth_failure` | 5760 单次失败 | ✅（噪音） |
| `failed_logon` | 5503 / 5551 PAM 失败 | ✅ |
| `suspicious_login` | 40112 多次失败后成功 | ✅ |
| `fim_tamper` | 550 文件完整性 | ✅ |
| `compliance_finding` | 190xx SCA 合规扫描 | ✅（自动关单，留给合规工作流） |
| `login_success` | 5501 / 5502 会话开关 | ✅（噪音） |
| `web_scan` | 311xx | ❌ 需要 target 上跑 HTTP 服务 |
| Windows 4625 | 60122 | ❌ 没有 Windows 容器 |

## 第一次实跑结果

```
采集：224 条
  compliance_finding 185
  failed_logon        13
  ssh_auth_failure    13
  login_success        6
  suspicious_login     3
  unknown              2
  ssh_bruteforce       1
  fim_tamper           1

replay：222 closed / 2 contained / actions 2 / audit_ok true
```

2 次处置都是 `block_ip`：一次来自 5763 聚合暴破，一次来自 5551 PAM 多失败聚合。

## 数据流

```
web-01 auth.log / /etc 变更
        ↓
wazuh-manager → lab/docker/manager-logs/alerts/alerts.json
        ↓
python -m secops.ingest.cli --source file
        ↓
lab/dataset/alerts.jsonl
```

## 排错

| 现象 | 处理 |
|---|---|
| manager 镜像拉不动 | 换镜像源，或按 `lab/wazuh/setup.sh` 走 VM 路线 |
| `web-01` 不注册 | `docker logs --tail 50 web-01`；agent 会调 `agent-auth -m manager` |
| `alerts.json` 不生成 | `docker exec wazuh-manager ls -l /var/ossec/logs/alerts/` |
| bind mount 失败 | 把 compose 里 manager 的 volume 换成 `wazuh-logs:/var/ossec/logs`，再 `docker cp` 取文件 |
| 想重来 | `.\down.ps1`；清日志删 `manager-logs/` |

## 停止

```powershell
.\down.ps1
```
