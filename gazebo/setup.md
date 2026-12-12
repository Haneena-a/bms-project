# دليل تشغيل وربط مشهد Gazebo (`bms_world4.sdf`)

يوضح هذا الدليل خطوات تشغيل العالم ثلاثي الأبعاد الخاص بمشروع نظام إدارة المباني (BMS)، والأسماء الموحدة للعناصر القابلة للتحكم، وأوامر الاختبار اللازمة لربطه مع جسر MQTT.

---

## 1. المتطلبات الأساسية
* **نظام التشغيل:** Ubuntu 24.04 (أو WSL مع دعم الواجهة الرسومية) + ROS 2 Jazzy.
* **المحاكي:** Gazebo Harmonic (`gz sim`).

للتأكد من تثبيت Gazebo على الجهاز:
```bash
gz sim --version
```

في حال لم يكن مثبّتاً، يمكن تثبيته بالأمر التالي:
```bash
sudo apt update && sudo apt install -y ros-jazzy-ros-gz
```

---

## 2. خطوات تشغيل المشهد
1. ضعي ملف `bms_world4.sdf` داخل مجلد `gazebo/` في المشروع.
2. افتحي الطرفية (Terminal) داخل نفس المجلد، ونفّذي الأمر التالي:
   ```bash
   gz sim bms_world4.sdf
   ```
3. **خطوة ضرورية:** بعد فتح نافذة Gazebo، اضغطي على زر التشغيل (**Play ▶**) أسفل يسار الشاشة لتفعيل المحاكاة والسماح باستقبال أوامر التحكم.

---

## 3. الأسماء والإحداثيات الموحدة (للربط مع جسر MQTT)
* **اسم العالم الداخلي (World Name):** `bms_world`

| العنصر | الأسماء داخل الملف | الإحداثيات / ملاحظات الربط |
| :--- | :--- | :--- |
| **مصابيح الغرف** | `light_Z1`، `light_Z2`، `light_Z3` | `Z1`: المكاتب، `Z2`: القاعة، `Z3`: الممر |
| **مؤشرات الإنذار (أحمر)** | `alert_Z1`، `alert_Z2`، `alert_Z3` | فوق أبواب الغرف وفي الممر (تبدأ مطفأة افتراضياً) |
| **الأشخاص (الإشغال)** | `person_Z1`<br>`person_Z2`<br>`person_Z2_b`<br>`person_Z3` | `person_Z1`: `(-2.5, 1.15)`<br>`person_Z2`: `(0.95, 0.35)`<br>`person_Z2_b`: `(4.15, 2.05)`<br>`person_Z3`: `(-1.1, -2.55)`<br>**للظهور:** `z: 0.10` \| **للإخفاء (غرفة فارغة):** `z: -5.0` |

---

## 4. أوامر اختبار التحكم (من طرفية ثانية أثناء التشغيل)

> **ملاحظة:** نجاح أي أمر يظهر في الطرفية بعبارة `data: true` مع تغيّر فوري داخل نافذة Gazebo.

### أ. التحكم بمصابيح الغرف
* **إطفاء مصباح واحد (مثال: `Z1`):**
  ```bash
  gz service -s /world/bms_world/light_config --reqtype gz.msgs.Light --reptype gz.msgs.Boolean --timeout 2000 --req 'name: "light_Z1", is_light_off: true'
  ```

* **تشغيل مصباح واحد (مثال: `Z1`):**
  ```bash
  gz service -s /world/bms_world/light_config --reqtype gz.msgs.Light --reptype gz.msgs.Boolean --timeout 2000 --req 'name: "light_Z1", is_light_off: false, intensity: 1.0'
  ```

* **إطفاء مصابيح المناطق الثلاث معاً بأمر واحد:**
  ```bash
  for l in light_Z1 light_Z2 light_Z3; do
    gz service -s /world/bms_world/light_config --reqtype gz.msgs.Light --reptype gz.msgs.Boolean --timeout 2000 --req "name: \"$l\", is_light_off: true"
  done
  ```

### ب. التحكم بمؤشرات الإنذار الحمراء
* **تشغيل إنذار عطل فوق باب `Z1`:**
  ```bash
  gz service -s /world/bms_world/light_config --reqtype gz.msgs.Light --reptype gz.msgs.Boolean --timeout 2000 --req 'name: "alert_Z1", is_light_off: false, intensity: 2.5'
  ```

* **إطفاء الإنذار:**
  ```bash
  gz service -s /world/bms_world/light_config --reqtype gz.msgs.Light --reptype gz.msgs.Boolean --timeout 2000 --req 'name: "alert_Z1", is_light_off: true'
  ```

### ج. التحكم بظهور وإخفاء الأشخاص (تمثيل الإشغال)
* **إخفاء شخص (مثال: `Z1` فارغة):**
  ```bash
  gz service -s /world/bms_world/set_pose --reqtype gz.msgs.Pose --reptype gz.msgs.Boolean --timeout 2000 --req 'name: "person_Z1", position: {x: -2.5, y: 1.15, z: -5.0}'
  ```

* **إعادة إظهار الشخص في مكانه:**
  ```bash
  gz service -s /world/bms_world/set_pose --reqtype gz.msgs.Pose --reptype gz.msgs.Boolean --timeout 2000 --req 'name: "person_Z1", position: {x: -2.5, y: 1.15, z: 0.10}'
  ```

---

## 5. فحص سلامة الملف (اختياري قبل التشغيل)
في حال تعديل ملف الـ SDF لاحقاً، يمكن التأكد من عدم وجود أخطاء في بنية XML عبر الأمر:
```bash
python3 -c "import xml.etree.ElementTree as ET; ET.parse('bms_world4.sdf'); print('XML OK!')"
```