# kick-clips relay

سيرفر صغير (Cloudflare Worker) كيخلي الموقع يقدر يشغل GitHub Actions للزوار.
بلا هاد الملف، الصفحة بوحدها ما تقدرش تبدا تشغيل — حيت تبدا تشغيل فـGitHub
كيحتاج توكن، والتوكن ما يقدرش يكون فصفحة عمومية.

## شنو كيدير

| الطريق | شنو كيدير |
| --- | --- |
| `POST /run` | كيتحقق من الرابط (فود كِيك ولا فيديو يوتيوب) والاختيارات، وكيبدا `workflow_dispatch`، وكيرجع `request_id` |
| `GET /status?id=...` | كيلقى التشغيل بالـID، وكيرجع الحالة + الخطوة + الملفات + `report.json`، وإلا فشل كيرجع السبب من `error.txt` |
| `GET /health` | جواب سريع |

## الإعداد

1. توكن GitHub (fine-grained) على هاد الريبو بوحدو، بهاد الصلاحيات:
   - **Actions**: Read and write
   - **Contents**: Read and write
   - **Workflows**: Read and write
   - **Metadata**: Read-only (إجباري)
2. من Cloudflare → Workers & Pages → Create → Worker، وسميه `kick-clips-api`.
3. حط الكود ديال `worker.js`، وبدل `wrangler.toml` بالمتغيرات:
   `OWNER`, `REPO`, `WORKFLOW`, `BRANCH`.
4. Settings → Variables and Secrets → زيد سر سميتو `GITHUB_TOKEN` وحط فيه التوكن.
5. Deploy، وخد الرابط: `https://kick-clips-api.<subdomain>.workers.dev`.
6. فـ`docs/assets/config.js` حط:

   ```js
   apiBase: "https://kick-clips-api.<subdomain>.workers.dev"
   ```

## من الـCLI (بديل)

```bash
export CLOUDFLARE_API_TOKEN=...     # توكن فيه Workers Scripts: Edit
export CLOUDFLARE_ACCOUNT_ID=...
npx wrangler deploy --config worker/wrangler.toml
npx wrangler secret put GITHUB_TOKEN --config worker/wrangler.toml
```

## حد الطلبات

`RATE_LIMIT` فـ`wrangler.toml` هو عدد التشغيلات لكل IP فالساعة (الافتراضي 4).
باش يخدم، خاصك KV namespace وتربطو بـ`RL`:

```bash
npx wrangler kv namespace create RL
```

بلا KV، السيرفر كيخدم عادي بلا حد. زيد KV إلا بغيتي تحمي حسابك من التخريب.

## ملاحظات

- التوكن ما كيتشافش فالصفحة: كيبقى غير فالسيرفر.
- يوتيوب: الوركفلو كيقبل رابط يوتيوب، وكيحلل الصوت بوحدو (ما كاينش شات).
  يوتيوب من بعد كيحجب سيرفرات GitHub بـ«confirm you're not a bot»؛ الحل secret
  سميتو `YT_COOKIES` فـالريبو (شوف README الرئيسي).
- الكليبات كيتحطو فـrelease بtag `clips-<request_id>`، وكيتنقّاو بعد 7 أيام.
- إلا بغيتي توقف الخدمة مؤقتاً: حيد `apiBase` من `docs/assets/config.js`.

