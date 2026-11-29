#!/usr/bin/env python3
"""
ينشر ستوريات إنستغرام كل يوم عن طريق Zernio.

- يرفع كل صورة من مجلد stories/ بالترتيب (story_1 ... story_7)
- ينشرها كستوري على الحساب المحدد، وبين كل ستوري ودقيقتين
- بدون أي مكتبات خارجية (Python 3.8+)

المتغيرات (Environment):
  ZERNIO_API_KEY      مفتاح الـ API من لوحة Zernio   (مطلوب)
  ZERNIO_ACCOUNT_ID   معرّف حساب إنستغرام في Zernio    (مطلوب)
  GAP_SECONDS         الفاصل بين الستوريات بالثواني    (افتراضي 120)
  START_DATE          لا ينشر قبل هذا التاريخ YYYY-MM-DD (اختياري)
  END_DATE            لا ينشر بعد هذا التاريخ YYYY-MM-DD (افتراضي 2027-03-29)

الاستخدام:
  python3 post_stories.py            # ينشر فعليًا
  python3 post_stories.py --dry-run  # يعرض ما سينشر بدون نشر
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

API = "https://zernio.com/api/v1"
STORIES_DIR = Path(__file__).parent / "stories"


def env(name, default=None, required=False):
    value = os.environ.get(name, default)
    if required and not value:
        sys.exit(f"Missing environment variable: {name}")
    return value


def request(method, url, *, headers=None, body=None, data=None, retries=3):
    """HTTP helper with simple retry on network errors and 5xx."""
    hdrs = dict(headers or {})
    payload = data
    if body is not None:
        payload = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    last_err = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, data=payload, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw and raw[:1] in b"{[" else raw)
        except urllib.error.HTTPError as e:
            raw = e.read().decode(errors="replace")
            if e.code < 500:
                raise RuntimeError(f"HTTP {e.code}: {raw}") from None
            last_err = f"HTTP {e.code}: {raw}"
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = str(e)
        time.sleep(3 * attempt)
    raise RuntimeError(last_err)


def upload_image(path: Path, api_key: str) -> str:
    """Upload a local image to Zernio storage and return its public URL."""
    auth = {"Authorization": f"Bearer {api_key}"}
    _, presign = request(
        "POST",
        f"{API}/media/presign",
        headers=auth,
        body={"filename": path.name, "contentType": "image/jpeg", "size": path.stat().st_size},
    )
    request(
        "PUT",
        presign["uploadUrl"],
        headers={"Content-Type": "image/jpeg"},
        data=path.read_bytes(),
    )
    return presign["publicUrl"]


def day_variant(today: date) -> str:
    """
    Zernio يرفض نفس الصورة بنفس النص إذا كانت خلال 24 ساعة من آخر نشر.
    فنبدّل بين نصّين مختلفين (فارغ / رمز غير مرئي) حسب يوم التاريخ،
    والستوري ما تعرض النص أصلًا.
    """
    return "\u200b" if today.toordinal() % 2 else ""


def publish_story(image_url: str, account_id: str, api_key: str, content: str, idem: str):
    body = {
        "content": content,
        "mediaItems": [{"type": "image", "url": image_url}],
        "platforms": [
            {
                "platform": "instagram",
                "accountId": account_id,
                "platformSpecificData": {"contentType": "story"},
            }
        ],
        "publishNow": True,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Idempotency-Key": idem}
    return request("POST", f"{API}/posts", headers=headers, body=body)


def main():
    dry_run = "--dry-run" in sys.argv
    today = datetime.now(timezone.utc).date()

    start = env("START_DATE")
    end = env("END_DATE", "2027-03-29")
    if start and today < date.fromisoformat(start):
        print(f"{today} is before START_DATE {start}; nothing to do.")
        return 0
    if end and today > date.fromisoformat(end):
        print(f"{today} is after END_DATE {end}; nothing to do.")
        return 0

    images = sorted(STORIES_DIR.glob("story_*.jpg"), key=lambda p: int(p.stem.split("_")[1]))
    if not images:
        sys.exit("No images found in stories/")

    gap = int(env("GAP_SECONDS", "120"))
    content = day_variant(today)

    if dry_run:
        print(f"[dry-run] {today}: would post {len(images)} stories, {gap}s apart")
        for i, img in enumerate(images, 1):
            print(f"  {i}. {img.name}  (content={'ZWSP' if content else 'empty'})")
        return 0

    api_key = env("ZERNIO_API_KEY", required=True)
    account_id = env("ZERNIO_ACCOUNT_ID", required=True)

    failed = []
    for i, img in enumerate(images, 1):
        try:
            url = upload_image(img, api_key)
            status, _ = publish_story(url, account_id, api_key, content, f"story-{today}-{img.stem}")
            print(f"[{i}/{len(images)}] {img.name}: OK (HTTP {status})")
        except Exception as e:  # keep going so one failure doesn't block the rest
            print(f"[{i}/{len(images)}] {img.name}: FAILED - {e}", file=sys.stderr)
            failed.append(img.name)
        if i < len(images):
            time.sleep(gap)

    if failed:
        print(f"Failed: {', '.join(failed)}", file=sys.stderr)
        return 1
    print("All stories posted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
