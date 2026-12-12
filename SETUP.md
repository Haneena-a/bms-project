# دليل التشغيل والإعداد الموحّد (BMS Project)

> **ملاحظة:** المشروع يعمل بالتشغيل المباشر على نظام التشغيل (بدون Docker).

## 1. المتطلبات والإصدارات المعتمدة
- **Python:** 3.10 أو أحدث
- **MQTT Broker:** Mosquitto (المنفذ الافتراضي `1883`، QoS 1، بدون Retain)
- **Node-RED:** لمعالجة البيانات وكشف الأعطال
- **InfluxDB:** الإصدار v2 حصراً
- **Grafana:** لعرض اللوحات الثلاث
- **Gazebo:** للعرض البصري ثلاثي الأبعاد (أولوية Should)

## 2. هيكلية مجلدات المشروع
- `artifacts/` : ملفات التبادل الثابتة (`data_v0..v2.csv`, `ground_truth_v1..v2.csv`, `baseline.json`, `alarms.csv`, `metrics.csv`)
- `simulator/` : كود الفيزياء وحقن الأعطال (دعاء)
- `bridge/` : جسر الربط بين MQTT و Gazebo (حنين)
- `gazebo/` : ملفات العالم ثلاثي الأبعاد SDF (ماسة)
- `node_red/` : تدفقات المعالجة وآلة الحالات (رهام)
- `influxdb/` : إعدادات قاعدة البيانات وقاموس الوسوم (أروى)
- `grafana/` : ملفات اللوحات وخط الأساس والتقييم (منار)
- `bacnet/` : وحدة قراءة BAC0 (غنى)

## 3. خطوات التشغيل (تُحدّث عند التكامل)
1. تشغيل وسيط Mosquitto.
2. تشغيل InfluxDB v2 و Grafana.
3. تشغيل Node-RED واستيراد التدفقات.
4. تشغيل محاكي Python وجسر Gazebo.

## 4. تثبيت وتشغيل وسيط MQTT وجسر Gazebo (Ubuntu/Linux)
### 1) تثبيت وتشغيل Mosquitto
sudo apt update
sudo apt install -y mosquitto mosquitto-clients
sudo service mosquitto start
### 2) تثبيت مكتبة paho-mqtt لبايثون
sudo apt install -y python3-paho-mqtt
### 3) تشغيل جسر Gazebo
python3 bridge/mqtt_to_gazebo.py

## 5. تشغيل مشهد Gazebo Sim وربطه مع الجسر (Ubuntu/Linux)

لتشغيل المحاكاة ثلاثية الأبعاد وربطها برسائل MQTT، نفتح **3 نوافذ للطرفية** داخل مجلد المشروع `bms-project`:

### النافذة الأولى: التأكد من تشغيل Mosquitto وفتح مشهد Gazebo
sudo service mosquitto start
gz sim gazebo/<اسم_الملف>.sdf

> **ملاحظة:** بعد فتح نافذة Gazebo، اضغط على زر التشغيل (**Play ▶**) أسفل يسار الشاشة لتفعيل التحديث الفوري للمصابيح والأشخاص.

### النافذة الثانية: تشغيل جسر الربط (MQTT → Gazebo)
python3 bridge/mqtt_to_gazebo.py

### النافذة الثالثة: الاختبار بالبث الوهمي (قبل ربط المحاكي الرئيسي)
python3 bridge/mock_publisher.py