import json
import math
import subprocess
import paho.mqtt.client as mqtt

BROKER = "localhost"
PORT = 1883
WORLD = "bms_world"

TOPICS = [
    ("bms/+/light_state", 1),
    ("bms/+/env", 1),
    ("bms/+/alert", 1),
]

# Visible poses extracted from SDF file: (x, y, z, yaw)
PEOPLE_POSES = {
    "Z1": [
        ("person_Z1", (-2.5, 1.15, 0.10, -2.65)),
    ],
    "Z2": [
        ("person_Z2", (0.95, 0.35, 0.10, -2.15)),
        ("person_Z2_b", (4.15, 2.05, 0.10, 1.85)),
    ],
    "Z3": [
        ("person_Z3", (-1.1, -2.55, 0.10, -1.35)),
    ],
}

# Full light specs extracted from Masa's SDF: (x, y, z, r, g, b, range)
LIGHT_SPECS = {
    "light_Z1": (-2.5, 1.5, 3.35, 1.0, 0.95, 0.85, 12.0),
    "light_Z2": (2.5, 1.5, 3.35, 1.0, 0.96, 0.88, 12.0),
    "light_Z3": (0.0, -2.5, 3.35, 0.88, 0.94, 1.0, 14.0),
    "alert_Z1": (-2.5, -1.20, 2.35, 1.0, 0.08, 0.08, 3.5),
    "alert_Z2": (2.5, -1.20, 2.35, 1.0, 0.08, 0.08, 3.5),
    "alert_Z3": (0.0, -1.25, 2.55, 1.0, 0.08, 0.08, 3.5),
}

def call_gz_service(service_name, req_type, req_payload):
    """Send a non-blocking command to Gazebo Sim via gz service."""
    cmd = [
        "gz", "service",
        "-s", f"/world/{WORLD}/{service_name}",
        "--reqtype", req_type,
        "--reptype", "gz.msgs.Boolean",
        "--timeout", "1000",
        "--req", req_payload,
    ]
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def set_gazebo_light(light_name, is_on, intensity_on=3.5):
    x, y, z, r, g, b, rng = LIGHT_SPECS.get(light_name, (0, 0, 3, 1, 1, 1, 10.0))
    if is_on:
        dr, dg, db, intensity, is_off = r, g, b, intensity_on, "false"
    else:
        dr, dg, db, intensity, is_off = 0.0, 0.0, 0.0, 0.0, "true"

    payload = (
        f'name: "{light_name}", type: POINT, '
        f'pose: {{position: {{x: {x}, y: {y}, z: {z}}}}}, '
        f'diffuse: {{r: {dr}, g: {dg}, b: {db}, a: 1.0}}, '
        f'specular: {{r: {dr * 0.5:.2f}, g: {dg * 0.5:.2f}, b: {db * 0.5:.2f}, a: 1.0}}, '
        f'range: {rng}, attenuation_constant: 0.16, '
        f'attenuation_linear: 0.13, attenuation_quadratic: 0.035, '
        f'intensity: {intensity}, is_light_off: {is_off}'
    )
    call_gz_service("light_config", "gz.msgs.Light", payload)
    print(f"[Gazebo] Light {light_name} -> {'ON' if is_on else 'OFF'}")

def set_model_pose(model_name, x, y, z, yaw=0.0):
    qz = math.sin(yaw / 2.0)
    qw = math.cos(yaw / 2.0)
    payload = (
        f'name: "{model_name}", '
        f'position: {{x: {x}, y: {y}, z: {z}}}, '
        f'orientation: {{x: 0.0, y: 0.0, z: {qz:.4f}, w: {qw:.4f}}}'
    )
    call_gz_service("set_pose", "gz.msgs.Pose", payload)

def update_gazebo_people(zone, occ_count):
    models = PEOPLE_POSES.get(zone, [])
    for idx, (model_name, (x, y, z, yaw)) in enumerate(models):
        if occ_count > idx:
            set_model_pose(model_name, x, y, z, yaw)
        else:
            # Hide person below the ground when unoccupied
            set_model_pose(model_name, x, y, -5.0, yaw)
    print(f"[Gazebo] Zone {zone} occupancy -> {occ_count}")

def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print("Successfully connected to Mosquitto! Listening for BMS messages...")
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
            set_gazebo_light(f"light_{zone}", bool(state), intensity_on=1.0)

        elif data_type == "env":
            occ = int(payload.get("occ", 0))
            update_gazebo_people(zone, occ)
        elif data_type == "alert":
            active = payload.get("active", payload.get("state", 0))
            set_gazebo_light(f"alert_{zone}", bool(active), intensity_on=2.5)

    except Exception as e:
        print("Error processing message:", e)

client = mqtt.Client()
client.on_connect = on_connect
client.on_message = on_message
client.connect(BROKER, PORT, 60)
client.loop_forever()