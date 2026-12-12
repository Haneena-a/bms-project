import json
import time
import paho.mqtt.client as mqtt

BROKER = "localhost"
PORT = 1883

client = mqtt.Client()
client.connect(BROKER, PORT, 60)

# Sequential test scenarios: (title, zone, light_state, occ, alert_active)
SCENARIOS = [
    ("Normal Operation (Working Hours)", "Z1", 1, 15, 0),
    ("Fault F1: After-Hours Lighting with No Occupancy [ALERT ON]", "Z1", 1, 0, 1),
    ("Disguised Event D2: Evening Cleaning Crew (3 persons) [ALERT OFF]", "Z1", 1, 3, 0),
    ("Fault F2: Stuck Lighting in Hall [ALERT ON]", "Z2", 1, 0, 1),
    ("Disguised Event D3: Weekend Meeting in Hall [ALERT OFF]", "Z2", 1, 10, 0),
    ("Fault F3: Corridor Lighting Stuck On with No Occupancy [ALERT ON]", "Z3", 1, 0, 1),
    ("Normal Corridor Shutdown [ALERT OFF]", "Z3", 0, 0, 0),
]

sim_time = 1700000000  # Default timestamp (Unix UTC)

print("Starting mock publisher to Mosquitto (with alert lights)...")

for title, zone, light_state, occ, alert_active in SCENARIOS:
    print(f"\n--- Publishing: {title} ({zone}) ---")

    # 1) Publish lighting state
    light_payload = json.dumps({"sim_time": sim_time, "state": light_state})
    client.publish(f"bms/{zone}/light_state", light_payload, qos=1, retain=False)

    # 2) Publish environment and occupancy data
    env_payload = json.dumps({
        "sim_time": sim_time,
        "temp_in": 23.5,
        "temp_out": 30.0,
        "occ": occ,
    })
    client.publish(f"bms/{zone}/env", env_payload, qos=1, retain=False)

    # 3) Publish alert beacon state (controls alert_Z1..Z3 in Gazebo)
    alert_payload = json.dumps({"sim_time": sim_time, "active": alert_active})
    client.publish(f"bms/{zone}/alert", alert_payload, qos=1, retain=False)

    sim_time += 300  # Increment by 5 minutes (Δt = 300s per contract)
    time.sleep(2.5)  # Wait 2.5 seconds to observe lights and alerts clearly

client.disconnect()
print("\nMock publishing finished successfully.")