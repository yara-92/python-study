#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
消息处理系统 —— 基于 RabbitMQ 语义的完整设计 + 可直接运行的故障模拟
================================================================
零外部依赖（仅标准库），单文件。运行：  python3 mq_system.py

为什么用"进程内 Broker"？
  这里的 Broker 严格复刻 RabbitMQ 的语义（Publisher Confirm / 手动 ACK / 持久化队列 /
  断连自动 requeue / DLX 死信 / prefetch=1 / 单活跃消费者），因此所有故障场景可以
  确定性地复现并自动断言。生产部署时，把 Broker 换成真实 RabbitMQ，
  业务层（Producer / Consumer / Ledger 幂等）无需改变。映射关系：

  本文件                              真实 RabbitMQ
  ---------------------------------  -------------------------------------------------
  Broker.publish + WAL(fsync)        durable queue + delivery_mode=2 + confirm_select
  Broker.fetch / ack                 basic_consume(auto_ack=False) / basic_ack
  drop_consumer → 未 ACK 消息回队首   连接断开(心跳超时) → unacked 消息自动 requeue 到原位置
  orders.0..N-1 分片队列              consistent-hash exchange（按 key 哈希）
  每分片同一时刻只有 1 条在途         x-single-active-consumer + basic_qos(prefetch_count=1)
  my_shards() 动态分配                多消费者竞争消费 / 消费者增减自动再平衡
  dead_letter()                      x-dead-letter-exchange=dlx → orders.dlq
  Ledger.apply (processed 表唯一键)   业务库 message_id 唯一约束 + 同事务落库
  Monitor                            Management API: messages_ready / messages_unacknowledged
"""
import json
import os
import random
import sqlite3
import tempfile
import threading
import time
import uuid
import zlib
from collections import defaultdict, deque

T0 = time.time()
_plock = threading.Lock()


def log(tag, msg):
    with _plock:
        print(f"[{time.time() - T0:6.2f}s] {tag:<8} {msg}", flush=True)


# ───────────────────────────── 异常 ─────────────────────────────
class ConfirmTimeout(Exception):   # 生产者没收到 Broker 的 publisher confirm
    pass


class ConnectionLost(Exception):   # 连接已被 Broker 判定断开（delivery tag 作废）
    pass


class ConsumerCrash(Exception):    # 消费者进程崩溃
    pass


class NetworkCut(Exception):       # 消费者网络中断（进程还活着，会重连）
    pass


class TransientError(Exception):   # 可重试错误：超时、下游 503 ...
    pass


class PermanentError(Exception):    # 不可重试错误：数据非法 → 直接进死信
    pass


# ───────────────────────────── Broker ─────────────────────────────
class Broker:
    """迷你 RabbitMQ：持久化(WAL) + 手动ACK + 断连requeue + 单分片串行投递。"""

    def __init__(self, wal_path, shards=4, fsync=True):
        self.shards = shards
        self.cv = threading.Condition(threading.RLock())
        self.queues = defaultdict(deque)   # 队列名 -> deque[(uid, msg)]
        self.inflight = {}                 # uid -> (queue, msg, consumer_id)
        self.busy = {}                     # queue -> uid（prefetch=1：每个分片同时只有 1 条在途）
        self.consumers = []                # 已注册、存活的消费者
        self.stats = defaultdict(int)
        self.drop_confirms = 0             # 故障注入：丢弃接下来 N 个 publisher confirm
        self.uid = 0
        self.fsync = fsync
        self.recovered = 0
        self._recover(wal_path)
        self.wal = open(wal_path, "a", encoding="utf-8")

    # —— 持久化 ——
    def _wal(self, rec):
        self.wal.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.wal.flush()
        if self.fsync:
            os.fsync(self.wal.fileno())

    def _recover(self, path):
        if not os.path.exists(path):
            return
        pending = {}
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:   # 崩溃时最后一行可能写了一半，丢弃
                    break
                self.uid = max(self.uid, r["uid"])
                if r["op"] == "pub":
                    pending[r["uid"]] = (r["q"], r["msg"])
                else:
                    pending.pop(r["uid"], None)
        for uid in sorted(pending):            # 按原始顺序恢复
            q, msg = pending[uid]
            msg["redelivered"] = True
            self.queues[q].append((uid, msg))
        self.recovered = len(pending)

    # —— 生产 ——
    def publish(self, queue, msg):
        with self.cv:
            self.uid += 1
            uid = self.uid
            self._wal({"op": "pub", "uid": uid, "q": queue, "msg": msg})   # 先落盘再入队
            self.queues[queue].append((uid, json.loads(json.dumps(msg))))
            self.stats["published"] += 1
            self.cv.notify_all()
            if self.drop_confirms > 0:          # 消息已持久化，但 confirm 在网络上丢了
                self.drop_confirms -= 1
                raise ConfirmTimeout()

    # —— 消费 ——
    def register(self, cid):
        with self.cv:
            self.consumers = sorted(set(self.consumers) | {cid})

    def my_shards(self, cid):
        with self.cv:
            if cid not in self.consumers:
                raise ConnectionLost("consumer 已被踢出")
            idx, n = self.consumers.index(cid), len(self.consumers)
            return [f"orders.{i}" for i in range(self.shards) if i % n == idx]

    def fetch(self, queue, cid):
        with self.cv:
            if cid not in self.consumers:
                raise ConnectionLost("consumer 已被踢出")
            q = self.queues[queue]
            if not q or queue in self.busy:     # 队空，或该分片已有在途消息 → 保序
                return None
            uid, msg = q.popleft()
            self.inflight[uid] = (queue, msg, cid)
            self.busy[queue] = uid
            return uid, msg

    def ack(self, uid, cid):
        with self.cv:
            ent = self.inflight.get(uid)
            if not ent or ent[2] != cid:
                raise ConnectionLost("delivery tag 已失效（连接已断开，消息已被 requeue）")
            queue = ent[0]
            del self.inflight[uid]
            self.busy.pop(queue, None)
            self._wal({"op": "ack", "uid": uid})
            self.stats["acked"] += 1

    def drop_consumer(self, cid):
        """连接断开/心跳超时：该消费者所有未 ACK 消息放回队首（保持原顺序），并触发再平衡。"""
        with self.cv:
            self.consumers = [c for c in self.consumers if c != cid]
            for uid, (q, msg, c) in sorted(self.inflight.items(), reverse=True):
                if c == cid:
                    msg["redelivered"] = True
                    self.queues[q].appendleft((uid, msg))
                    del self.inflight[uid]
                    self.busy.pop(q, None)
                    self.stats["requeued"] += 1
                    log("broker", f"消费者 {cid} 断开 → 未ACK消息回到 {q} 队首 (redelivered=true)")

    # —— 运维 ——
    def depth(self, queue):
        with self.cv:
            return len(self.queues[queue])

    def ready_total(self):
        return sum(self.depth(f"orders.{i}") for i in range(self.shards))

    def unacked(self):
        with self.cv:
            return len(self.inflight)

    def move_all(self, src, transform):
        """死信重放：先发布到目标队列，再从 src 确认移除（崩溃只会重复、不会丢）。"""
        n = 0
        with self.cv:
            for uid, msg in list(self.queues[src]):
                dst, new_msg = transform(msg)
                self.publish(dst, new_msg)
                self._wal({"op": "ack", "uid": uid})
                n += 1
            self.queues[src].clear()
        return n


# ───────────────────────────── 生产者 ─────────────────────────────
class Producer:
    """Publisher Confirm + 超时重发。message_id 在重发时保持不变 → 下游靠它去重。"""

    def __init__(self, broker, max_retries=5):
        self.broker, self.max_retries = broker, max_retries
        self.confirm_retries = 0

    def route(self, key):                       # 同 key 永远落同一分片 → 局部有序
        return f"orders.{zlib.crc32(key.encode()) % self.broker.shards}"

    def send(self, key, body):
        msg = {"id": uuid.uuid4().hex, "key": key, "body": body, "headers": {}, "redelivered": False}
        for attempt in range(self.max_retries):
            try:
                self.broker.publish(self.route(key), msg)
                return msg["id"]
            except ConfirmTimeout:
                self.confirm_retries += 1
                log("producer", f"未收到 confirm，重发 {key}#{body.get('seq')} (第{attempt + 1}次, id不变)")
                time.sleep(0.01 * 2 ** attempt)
        raise RuntimeError("发送失败，需落本地 outbox 再补偿")


# ───────────────────────────── 幂等落库 ─────────────────────────────
class Ledger:
    """业务账本。processed(msg_id) 唯一键 + 业务变更在【同一事务】里 → 幂等且原子。"""

    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.lock = threading.Lock()
        self.dups = 0
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS processed(msg_id TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS balance(key TEXT PRIMARY KEY, amount INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS applied(n INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, seq INTEGER);
        """)

    def apply(self, msg, crash=False):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                cur = self.db.execute("INSERT OR IGNORE INTO processed VALUES(?)", (msg["id"],))
                if cur.rowcount == 0:           # 已处理过 → 重复投递，直接跳过
                    self.db.execute("ROLLBACK")
                    self.dups += 1
                    return False
                b = msg["body"]
                self.db.execute("INSERT INTO balance VALUES(?,?) ON CONFLICT(key) DO UPDATE "
                                "SET amount=amount+excluded.amount", (msg["key"], b["amount"]))
                self.db.execute("INSERT INTO applied(key,seq) VALUES(?,?)", (msg["key"], b["seq"]))
                if crash:                       # 故障注入：事务提交前进程死亡
                    raise ConsumerCrash()
                self.db.execute("COMMIT")
                return True
            except BaseException:
                if self.db.in_transaction:
                    self.db.execute("ROLLBACK")
                raise

    def balances(self):
        with self.lock:
            return dict(self.db.execute("SELECT key, amount FROM balance"))

    def applied_log(self):
        with self.lock:
            return list(self.db.execute("SELECT key, seq FROM applied ORDER BY n"))


# ───────────────────────────── 故障注入 ─────────────────────────────
class Faults:
    def __init__(self, heartbeat=0.3):
        self.lock = threading.Lock()
        self.heartbeat = heartbeat          # Broker 判定连接死亡所需时间
        self.slow = 0.0                     # 每条消息处理耗时（模拟慢消费）
        self.poison = set()                 # 一直失败的消息 (key, seq)
        self.flaky = {}                     # (key, seq) -> 还要失败几次
        self.sets = defaultdict(set)        # crash_mid / crash_after / cut_ack

    def take(self, name, k):
        with self.lock:
            if k in self.sets[name]:
                self.sets[name].discard(k)
                return True
            return False

    def before_handle(self, msg):
        k = (msg["key"], msg["body"].get("seq"))
        if self.slow:
            time.sleep(self.slow)
        if k in self.poison:
            raise TransientError("下游服务 503")
        with self.lock:
            if self.flaky.get(k, 0) > 0:
                self.flaky[k] -= 1
                raise TransientError("下游超时")


# ───────────────────────────── 消费者 ─────────────────────────────
class Consumer(threading.Thread):
    def __init__(self, name, system):
        super().__init__(daemon=True)
        self.name_, self.sys, self.conn_no = name, system, 0
        self.cid = f"{name}#0"
        self.stop_evt = threading.Event()
        self.crashed = False
        self.count = 0

    @property
    def broker(self):
        return self.sys.broker

    def run(self):
        while not self.stop_evt.is_set():
            self.broker.register(self.cid)
            try:
                self.loop()
            except NetworkCut:
                log("consumer", f"{self.cid} 网络中断（ACK 未送达），等待重连…")
                time.sleep(self.sys.faults.heartbeat)          # Broker 靠心跳超时才发现
                self.broker.drop_consumer(self.cid)
                self.conn_no += 1
                self.cid = f"{self.name_}#{self.conn_no}"      # 重连 = 新连接
                log("consumer", f"{self.cid} 重连成功")
            except ConnectionLost as e:
                log("consumer", f"{self.cid} ACK 被拒绝：{e}")
                self.broker.drop_consumer(self.cid)
                self.conn_no += 1
                self.cid = f"{self.name_}#{self.conn_no}"
            except ConsumerCrash:
                log("consumer", f"{self.cid} 进程崩溃 ✘")
                time.sleep(self.sys.faults.heartbeat)
                self.broker.drop_consumer(self.cid)
                self.crashed = True
                return
        self.broker.drop_consumer(self.cid)

    def loop(self):
        while not self.stop_evt.is_set():
            got = False
            for q in self.broker.my_shards(self.cid):
                d = self.broker.fetch(q, self.cid)
                if d:
                    got = True
                    self.process(q, *d)
            if not got:
                time.sleep(0.004)

    def process(self, q, tag, msg):
        f, k, attempts = self.sys.faults, (msg["key"], msg["body"].get("seq")), 0
        while True:
            try:
                b = msg["body"]
                if not isinstance(b.get("amount"), int) or not isinstance(b.get("seq"), int):
                    raise PermanentError(f"消息体非法: amount={b.get('amount')!r}")
                f.before_handle(msg)
                applied = self.sys.ledger.apply(msg, crash=f.take("crash_mid", k))
                if not applied:
                    log("consumer", f"{self.cid} 幂等命中：{msg['key']}#{k[1]} 已处理过，跳过(仍ACK)"
                        f"{' [redelivered]' if msg['redelivered'] else ''}")
                break
            except PermanentError as e:
                return self.dead_letter(q, tag, msg, f"permanent: {e}", attempts)
            except TransientError as e:
                attempts += 1
                self.sys.retries += 1
                if attempts >= self.sys.max_attempts:
                    return self.dead_letter(q, tag, msg, f"retries exhausted: {e}", attempts)
                delay = 0.02 * 2 ** attempts                    # 指数退避（原地重试，保序）
                log("consumer", f"{self.cid} 处理 {msg['key']}#{k[1]} 失败({e})，{delay * 1000:.0f}ms 后第{attempts + 1}次尝试")
                time.sleep(delay)
        if f.take("crash_after", k):                            # 事务已提交，ACK 之前崩溃
            raise ConsumerCrash()
        if f.take("cut_ack", k):
            raise NetworkCut()
        self.broker.ack(tag, self.cid)
        self.count += 1

    def dead_letter(self, q, tag, msg, reason, attempts):
        dl = dict(msg)
        dl["headers"] = dict(msg["headers"], **{"x-death-reason": reason, "x-attempts": attempts, "x-origin": q})
        self.broker.publish("orders.dlq", dl)                   # 先进 DLQ，再 ACK 原消息
        self.broker.ack(tag, self.cid)
        log("consumer", f"{self.cid} {msg['key']}#{msg['body'].get('seq')} → 死信队列 ({reason})")


# ───────────────────────────── 监控 ─────────────────────────────
class Monitor(threading.Thread):
    def __init__(self, system, threshold, on_alert=None, interval=0.25, verbose=False):
        super().__init__(daemon=True)
        self.sys, self.threshold, self.on_alert = system, threshold, on_alert
        self.interval, self.verbose = interval, verbose
        self.stop_evt = threading.Event()
        self.alerting = False
        self.peak = 0
        self.alerts = 0

    def run(self):
        b = self.sys.broker
        prev, tick = b.stats["acked"], 0
        while not self.stop_evt.wait(self.interval):
            ready, unacked = b.ready_total(), b.unacked()
            rate = (b.stats["acked"] - prev) / self.interval
            prev = b.stats["acked"]
            self.peak = max(self.peak, ready)
            tick += 1
            eta = f"{ready / rate:.1f}s" if rate > 0 else "∞"
            if self.verbose and ready > 0 and tick % 2 == 0:
                log("monitor", f"ready={ready:<4} unacked={unacked} 消费速率={rate:5.0f}/s 预计清空={eta} "
                               f"消费者={len(b.consumers)} dlq={b.depth('orders.dlq')}")
            if ready > self.threshold and not self.alerting:
                self.alerting, self.alerts = True, self.alerts + 1
                log("monitor", f"⚠ 积压告警：ready={ready} > 阈值 {self.threshold}，预计清空 {eta} → 触发扩容")
                if self.on_alert:
                    self.on_alert(ready)
            elif ready < self.threshold // 4 and self.alerting:
                self.alerting = False
                log("monitor", f"✔ 积压恢复：ready={ready}")


# ───────────────────────────── 系统装配 ─────────────────────────────
class System:
    def __init__(self, workdir, shards=4, max_attempts=3, heartbeat=0.3):
        self.broker = Broker(os.path.join(workdir, "broker.wal"), shards)
        self.ledger = Ledger(os.path.join(workdir, "ledger.db"))
        self.faults = Faults(heartbeat)
        self.producer = Producer(self.broker)
        self.max_attempts, self.retries = max_attempts, 0
        self.consumers, self.target, self.n = [], 0, 0
        self.stopped = threading.Event()
        threading.Thread(target=self._supervise, daemon=True).start()

    def _supervise(self):                      # 相当于 k8s/systemd：崩溃自动拉起，保持副本数
        while not self.stopped.is_set():
            alive = [c for c in self.consumers if not c.crashed and not c.stop_evt.is_set()]
            for c in self.consumers:
                if c.crashed and c in self.consumers:
                    log("super", f"检测到 {c.name_} 退出，自动拉起新实例")
            self.consumers = alive
            while len(self.consumers) < self.target:
                self.n += 1
                c = Consumer(f"c{self.n}", self)
                c.start()
                self.consumers.append(c)
            while len(self.consumers) > self.target:
                self.consumers.pop().stop_evt.set()
            time.sleep(0.05)

    def scale_to(self, n):
        log("scaler", f"消费者副本数 {self.target} → {n}")
        self.target = n

    def wait_drain(self, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            if self.broker.ready_total() == 0 and self.broker.unacked() == 0:
                return True
            time.sleep(0.05)
        return False

    def shutdown(self):
        self.target = 0
        self.stopped.set()
        for c in list(self.consumers):
            c.stop_evt.set()
        for c in list(self.consumers):
            c.join(timeout=2)


# ───────────────────────────── 测试工具 ─────────────────────────────
def make_sent(users, per_user, rnd):
    order = [u for u in users for _ in range(per_user)]
    rnd.shuffle(order)
    seqs, out = defaultdict(int), []
    for u in order:
        seqs[u] += 1
        out.append((u, seqs[u], rnd.randint(1, 100)))
    return out


def publish_all(sys_, sent):
    for k, s, a in sent:
        sys_.producer.send(k, {"seq": s, "amount": a})


def verify(name, sys_, sent, skip_order=()):
    exp = defaultdict(int)
    for k, _, a in sent:
        exp[k] += a
    ok_bal = sys_.ledger.balances() == dict(exp)
    applied = sys_.ledger.applied_log()
    ok_once = len(applied) == len(sent) == len(set(applied))
    by = defaultdict(list)
    for k, s in applied:
        by[k].append(s)
    ok_order = all(v == sorted(v) for k, v in by.items() if k not in skip_order)
    ok = ok_bal and ok_once and ok_order
    log("verify", f"{'PASS ✔' if ok else 'FAIL ✘'} {name}: 不丢失/不重复生效={ok_once} 余额一致={ok_bal} "
                  f"同key有序={ok_order} (应{len(sent)}条, 实{len(applied)}条)")
    assert ok, name
    return ok


def banner(t):
    print(f"\n{'═' * 78}\n  {t}\n{'═' * 78}", flush=True)


# ───────────────────────────── 场景 ─────────────────────────────
def scenario_1_normal():
    banner("场景1  正常流程：生产者 → 4个分片队列 → 3个消费者（负载均衡 + 同key保序）")
    s = System(tempfile.mkdtemp())
    rnd = random.Random(1)
    sent = make_sent([f"user-{i}" for i in range(12)], 20, rnd)
    s.target = 3
    publish_all(s, sent)
    assert s.wait_drain()
    for c in s.consumers:
        log("balance", f"{c.name_} 负责分片 {s.broker.my_shards(c.cid)} 处理了 {c.count} 条")
    verify("正常流程", s, sent)
    s.shutdown()


def scenario_2_consumer_crash():
    banner("场景2  消费者崩溃：事务提交后/ACK前崩溃、事务提交前崩溃")
    s = System(tempfile.mkdtemp())
    rnd = random.Random(2)
    sent = make_sent([f"user-{i}" for i in range(8)], 15, rnd)
    s.faults.sets["crash_after"] |= {("user-1", 5), ("user-4", 9)}   # 业务已生效但没 ACK（最危险）
    s.faults.sets["crash_mid"] |= {("user-2", 7)}                     # 事务内崩溃 → 回滚，需重做
    s.target = 2
    publish_all(s, sent)
    assert s.wait_drain()
    log("recover", f"broker requeue 次数={s.broker.stats['requeued']}，幂等拦截重复={s.ledger.dups}")
    assert s.broker.stats["requeued"] == 3 and s.ledger.dups == 2
    verify("消费者崩溃", s, sent)
    s.shutdown()


def scenario_3_network():
    banner("场景3  网络中断 + 重复消费：丢 publisher confirm、丢消费者 ACK")
    s = System(tempfile.mkdtemp())
    rnd = random.Random(3)
    sent = make_sent([f"user-{i}" for i in range(8)], 15, rnd)
    s.faults.sets["cut_ack"] |= {("user-0", 3), ("user-6", 8)}
    s.target = 2
    s.broker.drop_confirms = 4                    # 前 4 次 confirm 丢失 → 生产者重发 → 队列里出现重复消息
    publish_all(s, sent)
    assert s.wait_drain()
    log("recover", f"生产者重发={s.producer.confirm_retries}（产生重复消息），幂等拦截重复={s.ledger.dups}")
    assert s.producer.confirm_retries == 4 and s.ledger.dups >= 4 + 2
    verify("网络中断/重复消费", s, sent)
    s.shutdown()


def scenario_4_retry_dlq():
    banner("场景4  消息重试 + 死信队列：瞬时故障自愈 / 重试耗尽 / 非法数据 / 人工修复后重放")
    s = System(tempfile.mkdtemp())
    rnd = random.Random(4)
    sent = make_sent([f"user-{i}" for i in range(6)], 10, rnd)
    s.faults.flaky[("vip-flaky", 1)] = 2          # 失败2次，第3次成功 → 不进DLQ
    s.faults.poison.add(("vip-poison", 1))        # 一直失败 → 3次后进DLQ
    s.target = 2
    publish_all(s, sent)
    s.producer.send("vip-flaky", {"seq": 1, "amount": 50})
    s.producer.send("vip-poison", {"seq": 1, "amount": 70})
    s.producer.send("vip-bad", {"seq": 1, "amount": "12.5USD"})          # 非法数据 → 不重试直接进DLQ
    assert s.wait_drain()
    time.sleep(0.2)
    dlq = s.broker.depth("orders.dlq")
    log("dlq", f"死信队列堆积 {dlq} 条（vip-flaky 重试后成功，不在其中）")
    assert dlq == 2
    for _, m in list(s.broker.queues["orders.dlq"]):
        log("dlq", f"  {m['key']}#{m['body']['seq']} reason={m['headers']['x-death-reason']} attempts={m['headers']['x-attempts']}")

    log("ops", "运维修复：下游恢复(清除故障) + 修正非法数据，然后重放死信")
    s.faults.poison.clear()

    def fix_and_route(m):
        m = json.loads(json.dumps(m))
        if m["key"] == "vip-bad":
            m["body"]["amount"] = 125
        m["headers"], m["redelivered"] = {}, False                      # id 不变 → 重放同样幂等
        return s.producer.route(m["key"]), m
    log("ops", f"重放 {s.broker.move_all('orders.dlq', fix_and_route)} 条")
    assert s.wait_drain()
    time.sleep(0.1)
    sent += [("vip-flaky", 1, 50), ("vip-poison", 1, 70), ("vip-bad", 1, 125)]
    assert s.broker.depth("orders.dlq") == 0
    verify("重试/死信/重放", s, sent)
    s.shutdown()


def scenario_5_backlog():
    banner("场景5  消息积压：慢消费 → 监控告警 → 自动扩容 → 积压消化")
    s = System(tempfile.mkdtemp())
    rnd = random.Random(5)
    sent = make_sent([f"user-{i}" for i in range(16)], 40, rnd)
    s.faults.slow = 0.02                          # 每条 20ms → 单消费者约 50 条/秒
    s.target = 2
    mon = Monitor(s, threshold=150, on_alert=lambda ready: s.scale_to(4), verbose=True)
    mon.start()
    publish_all(s, sent)                          # 生产远快于消费
    assert s.wait_drain(60)
    time.sleep(0.6)
    mon.stop_evt.set()
    log("recover", f"积压峰值={mon.peak}，告警次数={mon.alerts}，最终消费者数={len(s.broker.consumers)}")
    assert mon.alerts >= 1 and mon.peak > 150
    verify("消息积压", s, sent)
    s.shutdown()


def scenario_6_broker_restart():
    banner("场景6  Broker 宕机重启：持久化消息零丢失")
    d = tempfile.mkdtemp()
    s1 = System(d)
    rnd = random.Random(6)
    sent = make_sent([f"user-{i}" for i in range(8)], 12, rnd)
    publish_all(s1, sent)                         # 无消费者 → 全部堆在队列里
    log("chaos", f"kill -9 Broker！此刻队列积压 {s1.broker.ready_total()} 条")
    s1.stopped.set()
    s1.broker.wal.close()
    s2 = System(d)                                # 重启：从 WAL 重放恢复
    log("recover", f"Broker 重启，从 WAL 恢复 {s2.broker.recovered} 条未ACK消息")
    assert s2.broker.recovered == len(sent)
    s2.target = 3
    assert s2.wait_drain()
    verify("Broker重启恢复", s2, sent)
    s2.shutdown()


if __name__ == "__main__":
    for fn in (scenario_1_normal, scenario_2_consumer_crash, scenario_3_network,
               scenario_4_retry_dlq, scenario_5_backlog, scenario_6_broker_restart):
        fn()
    banner("全部 6 个场景自检通过 ✔")
