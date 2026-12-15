"""
bacnet_sim_device.py  --  جهاز BACnet/IP افتراضي (يمثّل متحكّم المبنى B1).

يُشغَّل كعملية مستقلة، ويعرض نقاط المناطق الثلاث كـ Objects.
مصدر القيم (--source):
  demo : قيم اصطناعية بسيطة (لاختبار وحدتك لحالك قبل دمجها)
  mqtt : يسمع محاكي دعاء الفعلي (الموضوع bms/building/telemetry) ويحوّله لكائنات BACnet

تشغيل سريع:
  python bacnet_sim_device.py --ip 127.0.0.1/24 --port 47809 --source demo
"""
import argparse, asyncio, json, math
from datetime import datetime, timedelta, timezone

import BAC0
from BAC0.core.devices.local.factory import analog_input, binary_input, character_string

from points import (ALL_POINTS, DEVICE_ID, SIM_TIME_INSTANCE, SIM_TIME_NAME, BUILDING)

STEP = timedelta(minutes=5)                     # Δt المحاكاة (حسب التوصيف)
RATED = {"Z1": (4.0, 15.0, 30), "Z2": (6.0, 25.0, 80), "Z3": (1.5, 5.0, 10)}  # إنارة، تكييف، إشغال


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def declare_objects(dev):
    """يعرّف كل الكائنات ثم يسجّلها دفعة واحدة بالتطبيق."""
    last = None
    for zone_pts in ALL_POINTS.values():
        for p in zone_pts.values():
            if p.obj == "analogInput":
                last = analog_input(instance=p.instance, name=p.name, presentValue=0.0,
                                    description=p.name, properties={"units": p.units})
            else:
                last = binary_input(instance=p.instance, name=p.name, presentValue="inactive",
                                    description=p.name)
    last = character_string(instance=SIM_TIME_INSTANCE, name=SIM_TIME_NAME,
                            description="ISO-8601 UTC (sim_time)", presentValue="1970-01-01T00:00:00Z")
    last.add_objects_to_application(dev)


def set_point(dev, name, value):
    dev[name].presentValue = value


# ---------------- مصدر demo ----------------
async def run_demo(dev, tick):
    now = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)   # الأحد
    e_l = {z: 0.0 for z in ALL_POINTS}
    e_h = {z: 0.0 for z in ALL_POINTS}
    while True:
        h = now.hour + now.minute / 60
        workday = now.weekday() in (6, 0, 1, 2, 3)           # الأحد..الخميس
        t_out = 30 + 6 * math.sin(2 * math.pi * (h - 9) / 24)
        open_ = workday and 8 <= h < 16
        for z, pts in ALL_POINTS.items():
            lrated, hmax, omax = RATED[z]
            occ = int(omax * 0.6) if open_ else 0
            p_l = lrated if (open_ or occ) else 0.0
            p_h = min(hmax, max(0.0, 0.3 * (t_out - 24) * hmax / 6 * (1 if open_ else 0.1)))
            e_l[z] += p_l * STEP.total_seconds() / 3600
            e_h[z] += p_h * STEP.total_seconds() / 3600
            set_point(dev, pts["lgt_p"].name, p_l)
            set_point(dev, pts["hvac_p"].name, p_h)
            set_point(dev, pts["lgt_e"].name, e_l[z])
            set_point(dev, pts["hvac_e"].name, e_h[z])
            set_point(dev, pts["t_in"].name, 24.0 if open_ else 27.5)
            set_point(dev, pts["t_out"].name, t_out)
            set_point(dev, pts["occ"].name, float(occ))
            set_point(dev, pts["lgt_state"].name, "active" if p_l > 0 else "inactive")
        set_point(dev, SIM_TIME_NAME, iso(now))
        now += STEP
        await asyncio.sleep(tick)


# ---------------- مصدر mqtt ----------------
TELEMETRY_TOPIC = "bms/building/telemetry"      # موضوع محاكي دعاء الفعلي (سجل واحد لكل منطقة بكل خطوة زمنية)


def _num(d, key, scale=1.0):
    """يرجع float أو None (القيمة الناقصة/NaN لا تُكتب بدل ما نكتب صفر مختلق)."""
    v = d.get(key)
    return None if v is None else float(v) * scale


def apply_telemetry(dev, d, pending):
    """
    يحوّل سجل محاكي دعاء (JSON واحد: sim_time, room_id, light_power_w, ...) إلى كائنات BACnet.
    الوحدات: W -> kW ، person_count -> OCC ، light_feedback ON/OFF -> active/inactive.
    SIM_TIME لا يتقدم إلا بعد وصول سجلات كل المناطق لنفس sim_time، حتى لا يقرأ القارئ لقطة نصفها قديم.
    """
    zone = d.get("room_id")
    pts = ALL_POINTS.get(zone)
    if not pts:
        return
    mapping = {
        "lgt_p":  _num(d, "light_power_w", 0.001),
        "hvac_p": _num(d, "hvac_power_w", 0.001),
        "lgt_e":  _num(d, "light_energy_kwh"),
        "hvac_e": _num(d, "hvac_energy_kwh"),
        "t_in":   _num(d, "temperature"),
        "t_out":  _num(d, "outdoor_temperature"),
        "occ":    _num(d, "person_count"),
    }
    for key, val in mapping.items():
        if val is not None:
            set_point(dev, pts[key].name, val)
    state = str(d.get("light_feedback", d.get("light_command", "OFF"))).upper()
    set_point(dev, pts["lgt_state"].name, "active" if state in ("ON", "1", "TRUE") else "inactive")

    t = int(d["sim_time"])
    pending.setdefault(t, set()).add(zone)
    if len(pending[t]) == len(ALL_POINTS):
        set_point(dev, SIM_TIME_NAME, iso(datetime.fromtimestamp(t, timezone.utc)))
        for old in [k for k in pending if k <= t]:
            del pending[old]


def apply_contract(dev, topic, data):
    """الصيغة القديمة المقترحة بالتوصيف: bms/<Z>/power/light {t, kw} ... (احتياطي)."""
    mapping = {
        ("power/light", "kw"): "lgt_p", ("power/hvac", "kw"): "hvac_p",
        ("energy/light", "kwh"): "lgt_e", ("energy/hvac", "kwh"): "hvac_e",
        ("env", "t_in"): "t_in", ("env", "t_out"): "t_out", ("env", "occ"): "occ",
    }
    parts = topic.split("/")
    zone, suffix = parts[1], "/".join(parts[2:])
    pts = ALL_POINTS.get(zone)
    if not pts:
        return
    for field, val in data.items():
        if field == "t":
            set_point(dev, SIM_TIME_NAME, iso(datetime.fromtimestamp(int(val), timezone.utc)))
        elif (suffix, field) in mapping:
            set_point(dev, pts[mapping[(suffix, field)]].name, float(val))
        elif suffix == "light_state" and field == "on":
            set_point(dev, pts["lgt_state"].name, "active" if val else "inactive")


async def run_mqtt(dev, host, port, tick):
    import paho.mqtt.client as mqtt
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)      # paho-mqtt >= 2
    except AttributeError:
        client = mqtt.Client()                                      # paho-mqtt 1.x
    pending = {}

    def on_message(_c, _u, msg):
        try:
            data = json.loads(msg.payload)
            if msg.topic == TELEMETRY_TOPIC:
                apply_telemetry(dev, data, pending)
            elif msg.topic.startswith("bms/") and msg.topic.count("/") >= 2:
                apply_contract(dev, msg.topic, data)
        except Exception as e:                       # رسالة تالفة لا توقف الجهاز
            print("mqtt msg error:", e)

    client.on_message = on_message
    client.connect(host, port)
    client.subscribe(TELEMETRY_TOPIC, qos=1)
    client.subscribe("bms/+/power/#"); client.subscribe("bms/+/energy/#")
    client.subscribe("bms/+/env");     client.subscribe("bms/+/light_state")
    client.loop_start()
    print(f"subscribed to {TELEMETRY_TOPIC} (+ legacy per-zone topics)")
    while True:
        await asyncio.sleep(tick)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", default=None, help="مثال 127.0.0.1/24 (افتراضياً كشف تلقائي)")
    ap.add_argument("--port", type=int, default=47809)
    ap.add_argument("--device-id", type=int, default=DEVICE_ID)
    ap.add_argument("--source", choices=["demo", "mqtt"], default="demo")
    ap.add_argument("--tick", type=float, default=1.0, help="ثواني حقيقية لكل خطوة demo")
    ap.add_argument("--mqtt-host", default="localhost")
    ap.add_argument("--mqtt-port", type=int, default=1883)
    a = ap.parse_args()

    kw = dict(port=a.port, deviceId=a.device_id, localObjName=f"{BUILDING}_BMS_SIM")
    if a.ip:
        kw["ip"] = a.ip
    async with BAC0.start(**kw) as dev:
        declare_objects(dev)
        print(f"BACnet device {a.device_id} up on port {a.port}, source={a.source}")
        if a.source == "demo":
            await run_demo(dev, a.tick)
        else:
            await run_mqtt(dev, a.mqtt_host, a.mqtt_port, a.tick)


if __name__ == "__main__":
    asyncio.run(main())
