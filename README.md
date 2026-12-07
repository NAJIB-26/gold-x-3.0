# Streamlit App - GOLD-X 3.0

<!-- This file is created to preserve the original repository README content under its correct name. -->

# 🥇 GOLD-X 3.0 — نظام توقع أسعار الذهب

نظام متعدد الطبقات لتوقع أسعار الذهب يعتمد على:
- النموذج الاقتصادي (الدولار، العوائد، التضخم)
- نموذج التدفقات القسرية (المراكز المفتوحة، حجم التداول)
- نموذج الذكاء الاصطناعي (فقاعة AI، ارتباط الأسهم)
- وحدة الركود التضخمي
- كاشف حالة السوق (NORMAL / STRESS / CRISIS)

## 🚀 التشغيل المحلي

git add requirements.txt
git commit -m "chore: bump streamlit to 1.37 for st.fragment support"
git push

## تحديث البيانات

يستقصي GitHub Actions عن حداثة البيانات كل 10 دقائق، لكنه لا يضمن تنفيذ cron في موعده. يتجاوز الفحص تحديث `data.json` إذا كان `updated_at` أحدث من 40 دقيقة، ويشترط 30 دقيقة على الأقل بين بدايتي تشغيل updater الفعلية، حتى بعد الفشل. يحاول `workflow_dispatch` اليدوي فرض التحديث متى تجاوز هذا الحد الأدنى؛ أي timestamp مفقود أو غير صالح يفشل بوضوح بدل التخمين. لا يلزم إعداد خدمة أو سر جديد.
