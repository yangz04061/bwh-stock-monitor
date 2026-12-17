#!/usr/bin/env python3
"""
搬瓦工 (BandwagonHost) 限量/低价套餐库存监控, 有货推送到微信 (Server酱 / PushPlus).
只用 Python 标准库, 适合 NAS / Docker 长期运行.

判断方法: 访问 cart.php?a=add&pid=N
  - 页面含 "Out of Stock"                 -> OOS    缺货
  - 跳转到 confproduct, 写明需邀请码       -> INVITE 不提醒
  - 跳转到 confproduct                    -> AVAIL  有货
  - 跳回 cart.php 首页                    -> NONE   不存在
  - 网络错误                              -> ERR

命令行:
  python bwh_monitor.py              持续监控
  python bwh_monitor.py --once       查一次重点套餐并打印
  python bwh_monitor.py --test-push  发一条测试消息到微信
配置全部用环境变量, 见 .env.example
"""
import http.cookiejar
import json
import logging
import os
import random
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime


def env_str(name, default=""):
    return os.environ.get(name, default).strip()


def env_int(name, default):
    v = env_str(name)
    return int(v) if v else default


def env_pids(name, default):
    v = env_str(name, default)
    return [int(x) for x in re.split(r"[,\s]+", v) if x]


BASE_URL = "https://bandwagonhost.com/cart.php?a=add&pid="
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

WATCH_PIDS = env_pids("WATCH_PIDS", "87,145,156,157,162,163,164,179")   # 每轮都查
EXCLUDE_PIDS = set(env_pids("EXCLUDE_PIDS", "151,152,159"))              # 永不提醒(需邀请码)
INTERVAL_SEC = env_int("INTERVAL_SEC", 60)           # 重点检查间隔
FULL_SCAN_MIN = env_int("FULL_SCAN_MIN", 10)         # 全量扫描间隔
REPEAT_MIN = env_int("REPEAT_MIN", 10)               # 仍有货时重复提醒间隔
REPEAT_MAX = env_int("REPEAT_MAX", 2)                # 首次之外最多再提醒几次
HEALTH_ALERT_HOURS = env_int("HEALTH_ALERT_HOURS", 6)  # 异常告警最短间隔
NOTIFY_ON_START = env_str("NOTIFY_ON_START", "1") == "1"

SERVERCHAN_KEY = env_str("SERVERCHAN_KEY")   # Server酱 SendKey (SCT... 或 sctp...)
PUSHPLUS_TOKEN = env_str("PUSHPLUS_TOKEN")   # PushPlus token
PUSH_URL = env_str("PUSH_URL")               # 通用 GET 推送, 支持 {title} {body}

DATA_DIR = env_str("DATA_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
STATE_FILE = os.path.join(DATA_DIR, "state.json")
LOG_FILE = os.path.join(DATA_DIR, "bwh_monitor.log")

log = logging.getLogger("bwh")


def setup_logging():
    os.makedirs(DATA_DIR, exist_ok=True)
    fmt = logging.Formatter("[%(asctime)s] %(message)s", "%Y-%m-%d %H:%M:%S")
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(LOG_FILE, encoding="utf-8")):
        h.setFormatter(fmt)
        log.addHandler(h)
    log.setLevel(logging.INFO)


# ---------------------------------------------------------------- 查询

def get_status(pid):
    url = BASE_URL + str(pid)
    res = {"pid": pid, "status": "ERR", "name": "", "price": "", "url": url}
    # 每次新会话, 避免购物车累积
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    try:
        with opener.open(req, timeout=30) as r:
            final = r.geturl()
            html = r.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        res["name"] = str(e)
        return res

    if "Out of Stock" in html:
        res["status"] = "OOS"
    elif "confproduct" in final:
        res["status"] = "INVITE" if "Invite code required" in html else "AVAIL"
        text = re.sub(r"(?s)<script.*?</script>", "", html)
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text).replace("&nbsp;", " "))
        m = re.search(r"Self-managed - (.+?)\s*(\*\*|SSD:|RAM:)", text)
        if m:
            res["name"] = m.group(1).strip()
        prices = list(dict.fromkeys(re.findall(r"\$[\d.]+ USD [A-Za-z\-]+", html)))
        res["price"] = " / ".join(prices)
    else:
        res["status"] = "NONE"
    return res


# ---------------------------------------------------------------- 推送

def _post(url, data, as_json=False):
    if as_json:
        body, ctype = json.dumps(data).encode(), "application/json"
    else:
        body, ctype = urllib.parse.urlencode(data).encode(), "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers={"Content-Type": ctype, "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def push(title, body):
    """推送到所有已配置的渠道, 返回是否至少一个成功."""
    ok = False
    if SERVERCHAN_KEY:
        try:
            m = re.match(r"sctp(\d+)t", SERVERCHAN_KEY)
            url = (f"https://{m.group(1)}.push.ft07.com/send/{SERVERCHAN_KEY}.send" if m
                   else f"https://sctapi.ftqq.com/{SERVERCHAN_KEY}.send")
            resp = json.loads(_post(url, {"title": title, "desp": body}))
            if resp.get("code") == 0:
                ok = True
            else:
                log.info("Server酱推送失败: %s", resp)
        except Exception as e:  # noqa: BLE001
            log.info("Server酱推送异常: %s", e)
    if PUSHPLUS_TOKEN:
        try:
            resp = json.loads(_post("https://www.pushplus.plus/send",
                                    {"token": PUSHPLUS_TOKEN, "title": title,
                                     "content": body, "template": "markdown"}, as_json=True))
            if resp.get("code") == 200:
                ok = True
            else:
                log.info("PushPlus推送失败: %s", resp)
        except Exception as e:  # noqa: BLE001
            log.info("PushPlus推送异常: %s", e)
    if PUSH_URL:
        try:
            u = (PUSH_URL.replace("{title}", urllib.parse.quote(title))
                         .replace("{body}", urllib.parse.quote(body)))
            urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=20).read()
            ok = True
        except Exception as e:  # noqa: BLE001
            log.info("PUSH_URL推送异常: %s", e)
    if not (SERVERCHAN_KEY or PUSHPLUS_TOKEN or PUSH_URL):
        log.info("未配置推送渠道 (SERVERCHAN_KEY / PUSHPLUS_TOKEN / PUSH_URL), 仅写日志")
    return ok


# ---------------------------------------------------------------- 状态

class Monitor:
    def __init__(self):
        self.state = {}          # pid(str) -> {"status", "alerts", "last_alert"}
        self.watch = list(dict.fromkeys(WATCH_PIDS))
        self.last_health_alert = 0.0
        self.err_rounds = 0
        self.load()

    def load(self):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                d = json.load(f)
            self.state = d.get("state", {})
            for p in d.get("extra_watch", []):
                if p not in self.watch:
                    self.watch.append(p)
            log.info("已加载上次状态: %d 个 pid", len(self.state))
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa: BLE001
            log.info("状态文件读取失败, 重新建立基线: %s", e)

    def save(self):
        extra = [p for p in self.watch if p not in WATCH_PIDS]
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"state": self.state, "extra_watch": extra}, f, ensure_ascii=False)
        os.replace(tmp, STATE_FILE)

    def alert(self, r, nth):
        tag = "有货" if nth == 1 else f"仍有货 (第{nth}次提醒)"
        title = f"搬瓦工{tag}: {r['name'] or 'pid=' + str(r['pid'])} {r['price']}"[:100]
        body = (f"**{r['name'] or '未知套餐'}**\n\n价格: {r['price'] or '未知'}\n\n"
                f"pid: {r['pid']}\n\n购买: [{r['url']}]({r['url']})\n\n"
                f"时间: {datetime.now():%Y-%m-%d %H:%M:%S}")
        log.info("*** %s *** pid=%s %s %s", tag, r["pid"], r["name"], r["price"])
        push(title, body)

    def health_alert(self, msg):
        log.info("!!! 异常: %s", msg)
        if time.time() - self.last_health_alert >= HEALTH_ALERT_HOURS * 3600:
            self.last_health_alert = time.time()
            push("搬瓦工监控异常", f"{msg}\n\n时间: {datetime.now():%Y-%m-%d %H:%M:%S}")

    def check(self, pids):
        results = []
        for pid in pids:
            r = get_status(pid)
            results.append(r)
            key = str(pid)
            prev = self.state.get(key, {})
            prev_status = prev.get("status")
            now = time.time()

            if r["status"] == "ERR":
                log.info("pid=%s 请求失败: %s", pid, r["name"])
                time.sleep(0.3 + random.random() * 0.4)
                continue

            alertable = pid not in EXCLUDE_PIDS and (pid in self.watch or prev_status is not None)
            entry = {"status": r["status"], "alerts": prev.get("alerts", 0), "last_alert": prev.get("last_alert", 0)}

            if r["status"] == "AVAIL" and alertable:
                if prev_status != "AVAIL":
                    entry["alerts"], entry["last_alert"] = 1, now
                    self.alert(r, 1)
                    if pid not in self.watch:          # 补货的非重点套餐, 升级为每分钟检查
                        self.watch.append(pid)
                elif entry["alerts"] and entry["alerts"] <= REPEAT_MAX and now - entry["last_alert"] >= REPEAT_MIN * 60:
                    entry["alerts"] += 1
                    entry["last_alert"] = now
                    self.alert(r, entry["alerts"])
            elif r["status"] != "AVAIL":
                entry["alerts"] = 0
                if prev_status and prev_status != r["status"]:
                    log.info("pid=%s 状态变化: %s -> %s", pid, prev_status, r["status"])
                    if prev_status == "NONE" and r["status"] == "OOS" and pid not in self.watch:
                        log.info("pid=%s 新出现(暂缺货), 加入重点监控", pid)
                        self.watch.append(pid)

            self.state[key] = entry
            time.sleep(0.3 + random.random() * 0.4)
        self.save()
        return results

    def full_scan(self):
        known = [int(k) for k, v in self.state.items() if v.get("status") != "NONE"]
        top = max(known + [180]) + 20
        log.info("全量扫描 1..%d ...", top)
        res = self.check(range(1, top + 1))
        n_ok = sum(r["status"] in ("AVAIL", "INVITE") for r in res)
        n_err = sum(r["status"] == "ERR" for r in res)
        log.info("全量扫描完成: 可下单 %d, 失败 %d", n_ok, n_err)
        # 常规在售套餐通常有几十个, 一个都看不到说明被拦截或页面改版
        if n_ok == 0 or n_err > len(res) / 2:
            self.health_alert(f"全量扫描异常: 可下单 {n_ok} 个, 请求失败 {n_err}/{len(res)}, 可能被限流或页面改版")

    def run(self):
        log.info("开始监控. 重点 pid: %s; 排除: %s; 间隔 %ds; 全量扫描每 %d 分钟",
                 self.watch, sorted(EXCLUDE_PIDS), INTERVAL_SEC, FULL_SCAN_MIN)
        if NOTIFY_ON_START:
            push("搬瓦工监控已启动", f"重点 pid: {self.watch}\n\n时间: {datetime.now():%Y-%m-%d %H:%M:%S}")
        last_full = 0.0
        while True:
            try:
                if time.time() - last_full >= FULL_SCAN_MIN * 60:
                    self.full_scan()
                    last_full = time.time()
                else:
                    res = self.check(self.watch)
                    log.info("重点检查: %s", " ".join(f"{r['pid']}={r['status']}" for r in res))
                    self.err_rounds = self.err_rounds + 1 if all(r["status"] == "ERR" for r in res) else 0
                    if self.err_rounds >= 5:
                        self.health_alert(f"连续 {self.err_rounds} 轮请求全部失败, 请检查 NAS 网络")
            except Exception as e:  # noqa: BLE001
                log.info("本轮异常: %s", e)
            time.sleep(INTERVAL_SEC + random.randint(0, 15))


def main():
    setup_logging()
    if "--test-push" in sys.argv:
        ok = push("搬瓦工监控测试", f"如果你在微信看到这条, 推送配置正确.\n\n{datetime.now():%Y-%m-%d %H:%M:%S}")
        print("推送成功" if ok else "推送失败, 请检查配置")
        sys.exit(0 if ok else 1)
    if "--once" in sys.argv:
        for pid in WATCH_PIDS + sorted(EXCLUDE_PIDS):
            r = get_status(pid)
            print(f"{r['pid']:>4} {r['status']:<6} {r['name']:<30} {r['price']}")
            time.sleep(0.3)
        return
    Monitor().run()


if __name__ == "__main__":
    main()
