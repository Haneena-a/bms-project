import json
import paho.mqtt.client as mqtt

BROKER = "localhost"
PORT = 1883

TOPICS = [
    ("bms/+/light_state", 1),
    ("bms/+/env", 1),
]

def update_gazebo_light(zone, state):
    light_name = f"light_{zone}"  # light_Z1, light_Z2, light_Z3
    status = "ON" if state == 1 else "OFF"
    # سيُضاف هنا أمر Gazebo الفعلي بعد استلام ملف ماسة
    print(f"[Gazebo] light {light_name} is {status}")

def update_gazebo_people(zone, occ_count):
    # سيُضاف هنا أمر إظهار/تحريك الأشخاص بعد استلام ملف ماسة
    print(f"[Gazebo] there are {occ_count} in Zone {zone}")

def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print("Successfully connected to Mosquitto! Waiting for messages..")
        client.subscribe(TOPICS)
    else:
        print(f"Connection failed, error code: {rc}")

def on_message(client, userdata, msg):
    try:
        payload = json.loads(msg.payload.decode("utf-8"))
        parts = msg.topic.split("/")  # مثال: ['bms', 'Z1', 'light_state']
        zone = parts[1]
        data_type = parts[2]

        if data_type == "light_state":
            state = payload.get("state", payload.get("light_state", 0))
            update_gazebo_light(zone, state)
        elif data_type == "env":
            occ = payload.get("occ", 0)
            update_gazebo_people(zone, occ)
    except Exception as e:
        print("Error reading message", e)

client = mqtt.Client()
client.on_connect = on_connect
client.on_message = on_message
client.connect(BROKER, PORT, 60)
client.loop_forever()