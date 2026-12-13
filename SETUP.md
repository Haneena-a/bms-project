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
- `simulator/` : كود الفيزياء وحقن الأعطال وناشر MQTT (دعاء)
- `bridge/` : جسر الربط بين MQTT و Gazebo والناشر التجريبي (حنين)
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

## 4. تثبيت وتشغيل وسيط MQTT ومكتبات بايثون (Ubuntu/Linux)

### 1) تثبيت وتشغيل Mosquitto
```bash
sudo apt update
sudo apt install -y mosquitto mosquitto-clients
sudo service mosquitto start
```

### 2) تثبيت مكتبات بايثون المطلوبة (للجسر والمحاكي)
```bash
sudo apt install -y python3-paho-mqtt python3-pandas python3-yaml
```

## 5. تشغيل مشهد Gazebo Sim وربطه مع الجسر (Ubuntu/Linux)

لتشغيل المحاكاة ثلاثية الأبعاد وربطها برسائل MQTT، نفتح **3 نوافذ للطرفية** داخل مجلد المشروع `bms-project`:

### النافذة الأولى: التأكد من تشغيل Mosquitto وفتح مشهد Gazebo
```bash
cd ~/bms-project
sudo service mosquitto start
gz sim gazebo/<اسم_الملف>.sdf
```
> **ملاحظة:** بعد فتح نافذة Gazebo، اضغط على زر التشغيل (**Play ▶**) أسفل يسار الشاشة لتفعيل التحديث الفوري للمصابيح والأشخاص.

### النافذة الثانية: تشغيل جسر الربط (MQTT → Gazebo)
```bash
cd ~/bms-project
python3 bridge/mqtt_to_gazebo.py
```

### النافذة الثالثة: اختيار مصدر البيانات (التجريبي أو المحاكي الرئيسي)

* **أ) الاختبار السريع بالبث الوهمي (لاختبار الإضاءة والأشخاص ومصابيح الإنذار):**
  ```bash
  cd ~/bms-project
  python3 bridge/mock_publisher.py
  ```

* **ب) تشغيل محاكي البيانات الرئيسي (Simulator - دعاء):**
  ```bash
  cd ~/bms-project/simulator
  python3 mqtt_publisher.py --input ../artifacts/04_v1_fault_datasets/data_v1_f1.csv
  ```
  *(يمكن استبدال `data_v1_f1.csv` بأي ملف سيناريو آخر من مجلد `artifacts/`).*

## 6. أدوات التحقق وضبط سرعة العرض
- **مراقبة رسائل المحاكي المباشرة عبر Mosquitto:**
  ```bash
  mosquitto_sub -h localhost -t "bms/building/telemetry" -v
  ```
- **تبطئة سرعة العرض في Gazebo:** لتبطئة تغيّر الأضواء والأشخاص أثناء العرض، عدّل قيمة `interval_seconds` في ملف `simulator/config/mqtt_config.yaml` (مثلاً من `0.01` إلى `0.2` أو `0.5`).

## قاعدة البيانات الزمنية (InfluxDB v2)

* **دليل التثبيت والإعداد الكامل:** [`influxdb/README.md`](influxdb/README.md)
* **قاموس الوسوم والقياسات (المرجع الملزم للفريق):** [`influxdb/docs/TAGS_DICTIONARY.md`](influxdb/docs/TAGS_DICTIONARY.md)

### التشغيل السريع لتحميل بيانات الاختبار
بعد تثبيت InfluxDB وإنشاء المنظمة `bms` والـ Buckets (راجع `influxdb/README.md`):

```bash
pip install -r influxdb/requirements.txt
export INFLUX_TOKEN="YOUR_TOKEN"

# فحص بدون كتابة (يقرأ تلقائياً من artifacts/)
python3 influxdb/scripts/load_to_influx.py f1 --dry-run

# تحميل فعلي لملف واحد أو للكل (baseline, f1..f6, d2, d3, v2, all)
python3 influxdb/scripts/load_to_influx.py f1