"""
اختبار شامل بمحاكي دعاء الفعلي وبياناتها الحقيقية، بأمر واحد:

    python e2e_with_team_simulator.py

شو بيعمل (بالترتيب):
  1) يشغّل جهاز BACnet افتراضي يسمع رسائل دعاء.
  2) يشغّل قارئ BAC0 (وحدتك) يسأل الجهاز.
  3) يشغّل ناشر دعاء الحقيقي ببيانات حول بداية العطل F1 (من artifacts/ عندكم).
  4) يطبع خلاصة: بأي لحظة انتقلت الإنارة من 0 إلى 4 kW والغرفة فاضية.

يكتشف عنوان الشبكة لحاله. وإذا Mosquitto شغّال عندك (المنفذ 1883) بيستخدمه، وإلا بيشغّل بروكر بايثون مؤقت (يحتاج: pip install amqtt).
يُشغَّل من داخل مجلد bacnet/ الموجود بجذر المشروع بجانب simulator/ و artifacts/.
المتطلبات: requirements.txt + pyyaml + pandas.
"""
import asyncio, json, os, re, shutil, socket, subprocess, sys, tempfile
from datetime import datetime, timezone

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CSV = os.path.join(ROOT, "artifacts", "04_v1_fault_datasets", "data_v1_f1.csv")


def detect_ip():
    """عنوان الجهاز مع الـ mask الصحيح (مهم لاكتشاف BACnet). أو من BACNET_IP=<ip>/<mask>."""
    env = os.environ.get("BACNET_IP")
    if env:
        return env
    out = subprocess.run(["ip", "-4", "-o", "addr", "show", "scope", "global"],
                         capture_output=True, text=True).stdout
    m = re.search(r"inet (\d+\.\d+\.\d+\.\d+/\d+)", out)
    if not m:
        sys.exit("ما لقيت عنوان شبكة. شغّلي: BACNET_IP=<ip>/<mask> python e2e_with_team_simulator.py")
    return m.group(1)


def port_open(host, port):
    try:
        socket.create_connection((host, port), timeout=1).close()
        return True
    except OSError:
        return False


async def main():
    ip_cidr = detect_ip()
    host = ip_cidr.split("/")[0]
    print(f"[1/5] Network address used: {ip_cidr}")

    if not os.path.exists(CSV):
        sys.exit(f"ما لقيت {CSV}. لازم يكون مجلد bacnet/ داخل جذر المشروع.")

    work = tempfile.mkdtemp()
    sim = os.path.join(work, "simulator")
    shutil.copytree(os.path.join(ROOT, "simulator"), sim)            # نسخة، حتى ما نعدّل ملفات دعاء
    cfg = os.path.join(sim, "config", "mqtt_config.yaml")
    text = open(cfg).read()                                          # نقرأ أولاً (فتح الملف بوضع w يفرّغه)
    open(cfg, "w").write(re.sub(r"interval_seconds:\s*[\d.]+", "interval_seconds: 0.4", text))

    d = pd.read_csv(CSV)
    ts = pd.to_datetime(d["timestamp"], utc=True)
    d[(ts >= "2026-01-22T13:20:00Z") & (ts <= "2026-01-22T13:45:00Z")].to_csv(
        os.path.join(work, "window.csv"), index=False)

    broker = None
    if port_open("127.0.0.1", 1883):
        print("[2/5] Mosquitto is already running on 1883, reusing it")
    else:
        from amqtt.broker import Broker
        broker = Broker({"listeners": {"default": {"type": "tcp", "bind": "127.0.0.1:1883"}}, "sys_interval": 0,
                         "auth": {"allow-anonymous": True, "plugins": ["auth_anonymous"]},
                         "topic-check": {"enabled": False}})
        await broker.start(); await asyncio.sleep(1)
        print("[2/5] Mosquitto مو شغّال، شغّلت بروكر بايثون مؤقت")

    dev = subprocess.Popen([sys.executable, "-u", "bacnet_sim_device.py", "--ip", ip_cidr, "--port", "47809",
                            "--source", "mqtt"], cwd=HERE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("[3/5] Virtual BACnet device is starting up... (6s initialization)")
    await asyncio.sleep(6)

    rd = await asyncio.create_subprocess_exec(
        sys.executable, "-u", "bacnet_reader.py", "--ip", ip_cidr, "--port", "47808",
        "--target", f"{host}:47809", "--dry-run", "--interval", "0.2", "--cycles", "6",
        cwd=HERE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    await asyncio.sleep(2)
    print("[4/5] Publishing Doaa's real dataset (approx. 10s)...")
    pub = await asyncio.create_subprocess_exec(sys.executable, "mqtt_publisher.py", "--input",
                                               os.path.join(work, "window.csv"), cwd=sim,
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    await pub.wait()
    try:
        out, _ = await asyncio.wait_for(rd.communicate(), 30)
        lines = out.decode().splitlines()
    except asyncio.TimeoutError:
        rd.kill(); lines = []
    dev.terminate()
    if broker:
        await broker.shutdown()
    shutil.rmtree(work, ignore_errors=True)

    # ---------- الخلاصة ----------
    light, occ = {}, {}
    for ln in lines:
        topic, _, body = ln.partition(" ")
        if not body.startswith("{"):
            continue
        j = json.loads(body)
        if topic.endswith("/Z1/power/light"):
            light[j["t"]] = j["kw"]
        elif topic.endswith("/Z1/env"):
            occ[j["t"]] = j["occ"]
    print("\n[5/5] Summary (Zone Z1, Offices):")
    if not light:
        print("   ما وصلت قراءات للقارئ. ارجعي للـ README قسم 'إذا ما اشتغل'.")
        return
    for t in sorted(light):
        when = datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M UTC")
        print(f"   {when}   Lighting = {light[t]:.1f} kW   Occupancy = {occ.get(t, '?')} persons")
    fault = [t for t in sorted(light) if light[t] > 0 and occ.get(t) == 0]
    if fault:
        when = datetime.fromtimestamp(fault[0], timezone.utc).strftime("%H:%M UTC")
        print(f"\n   ✅ Fault F1 detected at {when}: Lighting is ON while the room is unoccupied.")
        print("      Pipeline verified: Doaa's Simulator -> MQTT -> BACnet Device -> BAC0 Reader.")
    else:
        print("\n   ما انرصد العطل بهالقراءات.")


if __name__ == "__main__":
    asyncio.run(main())
