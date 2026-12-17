# 搬瓦工库存监控 (bwh-stock-monitor)

监控搬瓦工 (BandwagonHost) 限量/低价套餐补货，有货推送到微信。

- 重点套餐每 60 秒检查一次，全部套餐编号每 10 分钟扫描一次（能发现任意补货和新上架的限量版）
- 有货推送微信，仍有货时每 10 分钟再提醒，最多共 3 次
- 需要邀请码的套餐不提醒
- 被限流、断网、页面改版时推送异常告警
- 状态保存在 `data/`，重启不会重复提醒常规在售套餐

## 1. 准备微信推送（二选一）

- Server酱：<https://sct.ftqq.com>，微信扫码登录，复制 SendKey。免费版每天条数有限。
- PushPlus：<https://www.pushplus.plus>，微信扫码登录，复制 token。

## 2. 部署到 NAS (Docker)

```bash
git clone https://github.com/yangz04061/bwh-stock-monitor.git
cd bwh-stock-monitor
cp .env.example .env        # 编辑 .env, 填 SERVERCHAN_KEY 或 PUSHPLUS_TOKEN
docker compose run --rm bwh-monitor python /app/bwh_monitor.py --test-push   # 微信收到测试消息即可
docker compose up -d --build
docker compose logs -f      # 查看运行日志
```

私有仓库 clone 时需要 GitHub 账号和 [Personal Access Token](https://github.com/settings/tokens)（作为密码）。也可以在 GitHub 页面 Code → Download ZIP 下载后上传到 NAS。

群晖 Container Manager：把项目文件夹放到 NAS 上，创建 `.env`，然后 Container Manager → 项目 → 新增，路径选该文件夹，来源选"使用现有 docker-compose.yml"，构建并启动。

## 3. 不用 Docker

需要 Python 3.8+，无第三方依赖：

```bash
export SERVERCHAN_KEY=SCTxxxx
python3 bwh_monitor.py --test-push
nohup python3 bwh_monitor.py >/dev/null 2>&1 &
```

## 配置

全部通过 `.env` 设置，说明见 [.env.example](.env.example)。常用：

| 变量 | 默认 | 说明 |
|---|---|---|
| `WATCH_PIDS` | 87,145,156,157,162,163,164,179 | 每轮检查的重点 pid |
| `EXCLUDE_PIDS` | 151,152,159 | 永不提醒（需邀请码） |
| `INTERVAL_SEC` | 60 | 重点检查间隔（秒） |
| `FULL_SCAN_MIN` | 10 | 全量扫描间隔（分钟） |
| `REPEAT_MIN` / `REPEAT_MAX` | 10 / 2 | 重复提醒间隔与次数 |

## Windows 版

`bwh_monitor.ps1` + `start_monitor.bat` + `autostart.ps1` 是 Windows 桌面版（蜂鸣、系统通知、自动打开购买页）。NAS 版跑起来后，可用 `.\autostart.ps1 -Stop` 和 `.\autostart.ps1 -Remove` 停用。
