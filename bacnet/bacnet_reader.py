"""
bacnet_reader.py  --  وحدة قراءة BACnet (BAC0) تنشر القراءات بنفس صيغة عقد المشروع على MQTT.

القراءة فقط (Read-Only): الوحدة لا تكتب أي خاصية على أي جهاز.

تدفق كل دورة:
  1) تقرأ B1_SIM_TIME (الوقت الافتراضي)، وإذا ما تقدّم عن الدورة السابقة تتجاوز (منعاً للتكرار).
  2) تقرأ كل نقاط المناطق بالتوازي (presentValue).
  3) تبني رسائل MQTT حسب العقد وتنشرها تحت --topic-prefix.
  4) أي نقطة فشلت قراءتها: لا تُختلق لها قيمة؛ الرسالة التي تعتمد عليها تُحذف
     (الفجوة بحد ذاتها إشارة لقاعدة R5 بمحرك الكشف).

تشغيل:
  python bacnet_reader.py --ip 127.0.0.1/24 --port 47808 --target 127.0.0.1:47809 --dry-run
"""
import argparse, asyncio, json, logging
from datetime import datetime, timezone

import BAC0

from points import ALL_POINTS, DEVICE_ID, MESSAGES, SIM_TIME_INSTANCE

log = logging.getLogger("bacnet_reader")


# ---------------- النشر ----------------
class Publisher:
    """يطبع فقط (dry-run) أو ينشر على MQTT بـ QoS 1 وبدون retain حسب العقد."""

    def __init__(self, host, port, dry_run):
        self.dry = dry_run
        self.client = None
        if not dry_run:
            import paho.mqtt.client as mqtt
            try:
                self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)   # paho-mqtt >= 2
            except AttributeError:
                self.client = mqtt.Client()                                   # paho-mqtt 1.x
            self.client.connect(host, port)
            self.client.loop_start()

    def publish(self, topic, payload: dict):
        body = json.dumps(payload, separators=(",", ":"))
        if self.dry:
            print(f"{topic} {body}")
        else:
            self.client.publish(topic, body, qos=1, retain=False)

    def close(self):
        if self.client:
            self.client.loop_stop()
            self.client.disconnect()


# ---------------- القراءة ----------------
class BacnetPoller:
    def __init__(self, bacnet, target, device_id, concurrency=8):
        self.b = bacnet
        self.target = target                      # "ip:port" أو "ip"
        self.device_id = device_id
        self.sem = asyncio.Semaphore(concurrency)

    async def read_pv(self, obj_type, instance):
        async with self.sem:
            return await self.b.read(f"{self.target} {obj_type} {instance} presentValue")

    async def check_device(self):
        name = await self.b.read(f"{self.target} device {self.device_id} objectName")
        log.info("connected to device %s (%s)", self.device_id, name)

    async def read_sim_time(self):
        v = await self.read_pv("characterstringValue", SIM_TIME_INSTANCE)
        return int(datetime.strptime(str(v), "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=timezone.utc).timestamp())

    async def read_zone(self, zone):
        """يرجع {key: value} للنقاط التي نجحت فقط."""
        pts = ALL_POINTS[zone]
        keys = list(pts)
        res = await asyncio.gather(*(self.read_pv(pts[k].obj, pts[k].instance) for k in keys),
                                   return_exceptions=True)
        out = {}
        for k, r in zip(keys, res):
            if isinstance(r, Exception) or r is None:
                log.warning("read failed %s: %s", pts[k].name, r)
            else:
                out[k] = r
        return out


def build_messages(zone, t, values, prefix):
    """يبني (topic, payload) لكل رسالة اكتملت كل حقولها."""
    msgs = []
    for suffix, fields in MESSAGES:
        payload = {"t": t}
        ok = True
        for field, (key, conv) in fields.items():
            if key not in values:
                ok = False
                break
            payload[field] = conv(values[key])
        if ok:
            msgs.append((f"{prefix}/{zone}/{suffix}", payload))
    return msgs


async def run(args):
    kw = dict(port=args.port)
    if args.ip:
        kw["ip"] = args.ip
    pub = Publisher(args.mqtt_host, args.mqtt_port, args.dry_run)
    try:
        async with BAC0.start(**kw) as bacnet:
            poller = BacnetPoller(bacnet, args.target, args.device_id)
            await poller.check_device()
            last_t, cycles = None, 0
            while True:
                try:
                    t = await poller.read_sim_time()
                except Exception as e:
                    log.error("sim_time read failed: %s", e)
                    t = None
                if t is not None and t > 0 and t != last_t:   # t=0 يعني الجهاز لسا ما استلم بيانات
                    zones = await asyncio.gather(*(poller.read_zone(z) for z in ALL_POINTS))
                    for z, vals in zip(ALL_POINTS, zones):
                        for topic, payload in build_messages(z, t, vals, args.topic_prefix):
                            pub.publish(topic, payload)
                    last_t = t
                    cycles += 1
                    if args.once or (args.cycles and cycles >= args.cycles):
                        break
                await asyncio.sleep(args.interval)
    finally:
        pub.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", default=None, help="واجهة القارئ، مثال 127.0.0.1/24 (افتراضياً كشف تلقائي)")
    ap.add_argument("--port", type=int, default=47808, help="منفذ القارئ نفسه")
    ap.add_argument("--target", default=f"127.0.0.1:47809", help="عنوان الجهاز ip[:port]")
    ap.add_argument("--device-id", type=int, default=DEVICE_ID)
    ap.add_argument("--interval", type=float, default=1.0, help="ثواني بين محاولات القراءة")
    ap.add_argument("--topic-prefix", default="bms_bacnet",
                    help="bms_bacnet أثناء التطوير؛ وbms عند الدمج النهائي بعد تعطيل المسار المباشر")
    ap.add_argument("--mqtt-host", default="localhost")
    ap.add_argument("--mqtt-port", type=int, default=1883)
    ap.add_argument("--dry-run", action="store_true", help="اطبع الرسائل بدون MQTT")
    ap.add_argument("--once", action="store_true", help="دورة واحدة ثم خروج")
    ap.add_argument("--cycles", type=int, default=0, help="عدد الدورات ثم خروج (0 = بلا نهاية)")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    asyncio.run(run(a))


if __name__ == "__main__":
    main()
