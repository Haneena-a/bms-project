import asyncio, json, subprocess, sys, time, os
IP = os.environ.get("BACNET_IP", "192.168.1.10/24")  # غيّريها لعنوان جهازك الفعلي (مو 127.0.0.1)
from amqtt.broker import Broker
import paho.mqtt.client as mqtt

CFG = {"listeners": {"default": {"type": "tcp", "bind": "127.0.0.1:1883"}},
       "sys_interval": 0, "auth": {"allow-anonymous": True, "plugins": ["auth_anonymous"]}, "topic-check": {"enabled": False}}
got = []
def mk():
    try: return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError: return mqtt.Client()

async def main():
    b = Broker(CFG); await b.start(); await asyncio.sleep(1)
    import os; D=os.path.dirname(os.path.abspath(__file__))
    sim = subprocess.Popen([sys.executable,"bacnet_sim_device.py","--ip",IP,"--port","47809","--source","mqtt"],cwd=D,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    await asyncio.sleep(6)
    sub = mk(); sub.on_message = lambda c,u,m: got.append((m.topic, m.payload.decode()))
    sub.connect("127.0.0.1",1883); sub.subscribe("bms_bacnet/#"); sub.loop_start()
    pub = mk(); pub.connect("127.0.0.1",1883); pub.loop_start()
    t = 1772400000
    msgs = {"bms/Z1/power/light":{"t":t,"kw":3.2},"bms/Z1/power/hvac":{"t":t,"kw":11.5},
            "bms/Z1/energy/light":{"t":t,"kwh":1234.5},"bms/Z1/energy/hvac":{"t":t,"kwh":5678.1},
            "bms/Z1/env":{"t":t,"t_in":24.1,"t_out":33.0,"occ":12},"bms/Z1/light_state":{"t":t,"on":True}}
    for k,v in msgs.items(): pub.publish(k, json.dumps(v), qos=1)
    await asyncio.sleep(2)
    rd = await asyncio.create_subprocess_exec(sys.executable,"bacnet_reader.py","--ip",IP,"--port","47808","--target",IP.split("/")[0]+":47809","--cycles","1",cwd=D)
    await asyncio.wait_for(rd.wait(), 40)
    await asyncio.sleep(1.5)
    print("RECEIVED on bms_bacnet/Z1/*:")
    for tpc,p in got:
        if "/Z1/" in tpc: print(" ",tpc,p)
    print("total msgs:",len(got))
    sim.terminate(); sub.loop_stop(); pub.loop_stop(); await b.shutdown()
asyncio.run(main())
