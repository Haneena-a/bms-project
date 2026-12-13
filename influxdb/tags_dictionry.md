# قاموس الوسوم — InfluxDB v2 (مشروع BMS)

المسؤولة: أروى  
الجهة المستفيدة: فريق المشروع (خصوصاً Node-RED وGrafana)  
المنفذ والمنظمة: http://localhost:8086 | Org: bms  

---

## 1. قواعد عامة ملزمة للجميع
* حصر الوسوم (Tags): يُسمح باستخدام 4 وسوم فقط، ويُمنع إضافة أي وسم آخر خارجها.
* حساسية الأحرف (Case-Sensitive): الالتزام التام بالأحرف الكبيرة والصغيرة كما هي محددة أدناه.
* الطابع الزمني (Timestamp): الاعتماد حصراً على sim_time (ثواني Unix بتوقيت UTC) وليس ساعة نظام التشغيل.
* الـ Bucket: يتم الاتفاق على اسم الـ Bucket النهائي مع الفريق (مثلاً bms أو حسب تسمية الحزم v0 / v1 / v2).

---

## 2. القيم المعتمدة للوسوم (Tags)

### أ) المنطقة (zone)
| المعنى | القيمة (Tag Value) |
| :--- | :--- |
| مكاتب | Z1 |
| قاعة | Z2 |
| ممر | Z3 |

### ب) نوع الحمل (load)
| المعنى | القيمة (Tag Value) |
| :--- | :--- |
| إنارة | light |
| تكييف | hvac |

### ج) القاعدة التي أطلقت الإنذار (rule)
| المعنى | القيمة (Tag Value) |
| :--- | :--- |
| إنارة بعد الدوام | R1 |
| إنارة عالقة | R2 |
| تكييف بلا إشغال | R3 |
| هبوط معامل الأداء | R4a |
| نقص القدرة القصوى | R4b |
| تجمد أو انقطاع القراءات | R5 |

### د) درجة الإنذار (severity)
| المعنى | القيمة (Tag Value) |
| :--- | :--- |
| إنذار مبدئي | warning |
| عطل مؤكد | fault |

---

## 3. القياسات (Measurements) والحقول (Fields)

| القياس (Measurement) | الحقول (Fields) | الوسوم المسموحة (Tags) |
| :--- | :--- | :--- |
| power | kw | zone, load |
| energy | kwh_total | zone, load |
| env | temp_in, temp_out, occ | zone |
| alarm | active, measured, expected | zone, rule, severity *(ويُضاف load عند الحاجة بالاتفاق مع رهام)* |

---

## 4. أمثلة كتابة صحيحة (Line Protocol)

`text
power,zone=Z1,load=hvac kw=12.5 1767225600
env,zone=Z1 temp_in=22.4,temp_out=31.0,occ=15 1767225600
alarm,zone=Z1,load=hvac,rule=R3,severity=warning active=1i,measured=12.5,expected=0.0 1767225600