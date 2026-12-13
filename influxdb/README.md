# ربط قاعدة البيانات الزمنية InfluxDB v2 — مشروع BMS

هذا المجلد هو قسم **قاعدة البيانات الزمنية (م4)**: إعداد InfluxDB، وتحميل بيانات الاختبار، وتوثيق هيكلة البيانات لباقي الفريق.

لا يحتوي هذا المستودع على أي توكن أو بيانات خام. التوكنات تُسلَّم بشكل خاص، وحزمة البيانات تأتي من صاحبة المحاكي (دعاء).

## محتويات المستودع

| الملف | الغرض |
|---|---|
| `docs/TAGS_DICTIONARY.md` | **المرجع الملزم**: القياسات والحقول والوسوم وقيمها |
| `scripts/load_to_influx.py` | تحميل ملفات CSV من الحزمة إلى InfluxDB وفق العقد |
| `requirements.txt` | مكتبات Python المطلوبة |
| `.gitignore` | يمنع رفع التوكنات والبيانات الخام |

## 1. إعدادات الاتصال

| البند | القيمة |
|---|---|
| الرابط | `http://localhost:8086` |
| المنظمة (org) | `bms` |
| الـ bucket للبيانات الحية | `bms` |
| الوقت | `sim_time` (ثواني Unix بتوقيت UTC)، وليس ساعة النظام |

> InfluxDB يعمل على الجهاز الذي ثُبّت عليه فقط. من أراد استخدامه على جهازه فليتبع الخطوات أدناه ليحصل على نسخة محلية مطابقة.

## 2. تثبيت InfluxDB (Ubuntu / WSL)

```bash
sudo apt update && sudo apt upgrade -y
curl -fsSL https://repos.influxdata.com/influxdata-archive.key | sudo gpg --dearmor -o /etc/apt/keyrings/influxdata-archive.gpg
echo 'deb [signed-by=/etc/apt/keyrings/influxdata-archive.gpg] https://repos.influxdata.com/debian stable main' | sudo tee /etc/apt/sources.list.d/influxdata.list
sudo apt update
sudo apt install -y influxdb2 influxdb2-cli
sudo systemctl enable --now influxdb
curl -s localhost:8086/health        # يجب أن يظهر "status":"pass"
```

إذا ظهر الخطأ `System has not been booted with systemd` في WSL، أضيفوا إلى `/etc/wsl.conf`:

```
[boot]
systemd=true
```

ثم نفذوا `wsl --shutdown` من PowerShell وأعيدوا فتح WSL.

## 3. الإعداد الأول

1. افتحوا `http://localhost:8086` وأنشئوا مستخدماً، والمنظمة `bms`، والـ bucket `bms`.
2. انسخوا الـ API Token من **Load Data ← API Tokens**.
3. اربطوا الـ CLI به:

```bash
influx config create -a -n bms -u http://localhost:8086 -t 'YOUR_TOKEN' -o bms
```

## 4. إنشاء الـ buckets

كل dataset في bucket **منفصل**. ملفات F1–F6 تغطي الفترة الزمنية نفسها، فلو كُتبت معاً في bucket واحد لدمج InfluxDB النقاط وكتب بعضها فوق بعض.

```bash
for b in bms_baseline bms_v1_f1 bms_v1_f2 bms_v1_f3 bms_v1_f4 bms_v1_f5 bms_v1_f6 bms_v1_d2 bms_v1_d3 bms_v2; do
  influx bucket create --name $b --org bms
done
influx bucket list     # Retention يجب أن تكون infinite
```

## 5. تحميل بيانات الاختبار

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

export INFLUX_TOKEN='YOUR_TOKEN'                       # لا تضعوه في أي ملف
export BMS_DATA_DIR=~/bms/handover_M2_M11_20261212     # مكان فك حزمة دعاء

python scripts/load_to_influx.py --dry-run             # فحص بدون كتابة
python scripts/load_to_influx.py baseline              # أو f1 ... f6 d2 d3 v2 أو all
```

- التحميل **آمن للتكرار**: إعادة التشغيل تكتب فوق النقاط نفسها ولا تنتج تكراراً.
- `bms_v2` هو الاختبار الأعمى النهائي. حمّلوه، لكن **لا تستخدموه لضبط العتبات**.

## 6. التحقق من التخزين

عدد نقاط `temp_in` في bucket (يجب أن يطابق الجدول):

```bash
influx query 'from(bucket:"bms_baseline") |> range(start: 2025-01-01T00:00:00Z, stop: 2027-01-01T00:00:00Z) |> filter(fn:(r)=>r._measurement=="env" and r._field=="temp_in") |> group() |> count()'
```

| الـ bucket | نقاط `env` المتوقعة | نقاط `power` لكل حمل |
|---|---|---|
| `bms_baseline` | 36,288 | 36,288 |
| `bms_v1_f1` … `bms_v1_f6`, `bms_v1_d2`, `bms_v1_d3` | 12,096 لكل واحد | 12,096 |
| `bms_v2` | 6,048 | 6,048 |

للتأكد أن الأحمال `light` و`hvac` فقط:

```bash
influx query 'from(bucket:"bms_baseline") |> range(start: 2025-01-01T00:00:00Z, stop: 2027-01-01T00:00:00Z) |> filter(fn:(r)=>r._measurement=="power" and r._field=="kw") |> group(columns:["load"]) |> count()'
```

## 7. للفريق

### Node-RED (رهام)
- ثبّتوا العقدة `node-red-contrib-influxdb`.
- في إعداد الخادم: الإصدار **2.0**، الرابط `http://localhost:8086`، وتوكن **كتابة فقط**.
- في عقدة `influxdb out`: المنظمة `bms`، والـ bucket `bms`، و**Time Precision = Seconds**.
  لأن `sim_time` بالثواني، وأي دقة أخرى تضع النقاط في تاريخ خاطئ (1970).
- التزموا بأسماء القياسات والوسوم في `docs/TAGS_DICTIONARY.md` حرفياً.

### Grafana (منار)
- أضيفوا Data Source من نوع **InfluxDB**، ولغة الاستعلام **Flux**.
- الرابط `http://localhost:8086`، والمنظمة `bms`، وتوكن **قراءة فقط**، والـ bucket الافتراضي `bms`.
- للتجارب على بيانات الاختبار غيّروا الـ bucket إلى `bms_baseline` أو `bms_v1_f*`.

## 8. الأمان

- لا يُكتب أي توكن داخل الكود أو الملفات أو لقطات الشاشة.
- توكن الأدمن يبقى عند أروى فقط. رهام تأخذ توكن كتابة، ومنار توكن قراءة.
- إذا ظهر توكن في مكان عام، احذفوه من **Load Data ← API Tokens** وأنشئوا بدلاً منه.

## 9. المرجع

التفاصيل الكاملة للقياسات والوسوم وقيمها: [`docs/TAGS_DICTIONARY.md`](docs/TAGS_DICTIONARY.md).
