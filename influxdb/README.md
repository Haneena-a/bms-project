# إعدادات الربط بقاعدة البيانات الزمنية — InfluxDB v2 (مشروع BMS)

يوضح هذا الدليل إعدادات الاتصال الأساسية وهيكلة البيانات المعتمدة لربط تدفقات Node-RED ولوحات Grafana وسكربتات Python بقاعدة البيانات دون تضمين أي مفاتيح سرية.

---

## 1. بيانات الاتصال الأساسية (Connection Settings)
* الرابط (URL): http://localhost:8086
* المنظمة (Organization): bms
* اسم الـ Bucket الأساسي: bms *(أو الـ buckets المخصصة للحزم حسب الاتفاق: bms_baseline, bms_v1_*, bms_v2)*
* الطابع الزمني (Timestamp): يعتمد حصراً على حقل sim_time بتوقيت UTC.

> تنبيه أمني: لا يُكتب الـ API Token داخل الكود أو ملفات التوثيق. يتم تمريره عبر متغير البيئة INFLUX_TOKEN أو إدخاله مباشرة في إعدادات العقدة/المصدر داخل Node-RED وGrafana.

---

## 2. طريقة تمرير الـ Token بأمان (Environment Variable)
قبل تشغيل سكربتات Python في التيرمينال:
`bash
export INFLUX_TOKEN="ضع_التوكن_الخاص_بك_هنا"