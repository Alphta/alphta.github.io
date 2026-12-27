#!/usr/bin/env python3
"""抓取豆瓣「读过」书单 → data/books.json + static/images/books/

用法：
  pip install -r scripts/requirements-books.txt
  python3 scripts/fetch_douban_books.py

原理：先访问 www.douban.com 拿到 bid cookie，再翻收藏页（否则 403）。
安全策略：抓取失败、被反爬拦截或数量异常缩水时不覆盖已有 books.json。
"""
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
OUT_JSON = Path(os.environ.get("BOOKS_JSON_OUT", str(ROOT / "data" / "books.json")))
IMG_DIR = Path(os.environ.get("BOOKS_IMG_DIR", str(ROOT / "static" / "images" / "books")))
USER = os.environ.get("DOUBAN_USER", "niviens")
PAGE_SIZE = 15
MAX_BOOKS = 1500

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

session = requests.Session()
session.trust_env = False  # 不使用 HTTP_PROXY/HTTPS_PROXY，避免代理机房 IP 被豆瓣拦截
session.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})

img_session = requests.Session()
img_session.trust_env = False
img_session.headers.update({"User-Agent": UA, "Referer": "https://book.douban.com/"})


def ensure_ok(r, label):
    if r.status_code != 200:
        raise RuntimeError(f"{label}: HTTP {r.status_code}")
    if "sec.douban.com" in r.url or "captcha" in r.url.lower():
        raise RuntimeError(f"{label}: 触发豆瓣安全验证 ({r.url})")


def warmup():
    r = session.get("https://www.douban.com/", timeout=20)
    ensure_ok(r, "warmup")


def parse_page(html):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for li in soup.select("li.subject-item"):
        img = li.select_one(".pic img")
        title_a = li.select_one("h2 a") or li.select_one(".title a")
        meta = li.select_one(".pub")
        rating = li.select_one("span[class^='rating']")
        date = li.select_one(".date")
        comment = li.select_one(".comment")
        if not title_a:
            continue
        url = (title_a.get("href", "") or "").split("?")[0].rstrip("/") + "/"
        rating_n = 0
        if rating:
            m = re.search(r"rating(\d)-t", " ".join(rating.get("class") or []))
            if m:
                rating_n = int(m.group(1))
        items.append({
            "title": title_a.get_text(strip=True),
            "url": url,
            "cover": (img.get("src") if img else "") or "",
            "meta": meta.get_text(" ", strip=True) if meta else "",
            "rating": rating_n,
            "date": " ".join(date.get_text(" ", strip=True).split()) if date else "",
            "comment": comment.get_text(" ", strip=True) if comment else "",
        })
    return items


def fetch_reviews():
    """抓「书评」列表（长评），按书目 URL 建索引；失败不影响书单主体"""
    out = {}
    start = 0
    while start < 500:
        url = f"https://www.douban.com/people/{USER}/reviews?start={start}"
        try:
            r = session.get(url, timeout=30)
        except requests.RequestException as e:
            print(f"  reviews start={start} 请求异常，跳过剩余书评: {e}", file=sys.stderr)
            break
        if r.status_code != 200:
            print(f"  reviews start={start} -> HTTP {r.status_code}，跳过剩余书评", file=sys.stderr)
            break
        soup = BeautifulSoup(r.text, "html.parser")
        items = soup.select(".review-list .review-item")
        if not items:
            break
        for it in items:
            a_book = it.select_one("a.subject-img")
            h = it.select_one("h2 a") or it.select_one(".title a")
            sc = it.select_one(".short-content, .review-short")
            if not (a_book and h):
                continue
            book_url = a_book.get("href", "").split("?")[0].rstrip("/") + "/"
            excerpt = " ".join(sc.get_text(" ", strip=True).split())[:140] if sc else ""
            out[book_url] = {
                "review_title": h.get_text(strip=True),
                "review_url": h.get("href", ""),
                "review_excerpt": excerpt,
            }
        if len(items) < 10:
            break
        start += 10
        time.sleep(1.0)
    return out


def is_image_bytes(head):
    return (
        head.startswith(b"\xff\xd8\xff")
        or head.startswith(b"\x89PNG\r\n\x1a\n")
        or head.startswith((b"GIF87a", b"GIF89a"))
        or (head.startswith(b"RIFF") and head[8:12] == b"WEBP")
    )


def valid_local_image(path):
    try:
        with open(path, "rb") as f:
            head = f.read(16)
        return path.stat().st_size > 500 and is_image_bytes(head)
    except OSError:
        return False


def download_cover(b):
    """封面按豆瓣 subject ID 命名，避免按位置编号在插新书时错位"""
    cover = b.get("cover", "")
    m = re.search(r"/subject/(\d+)", b["url"])
    if not cover or not m:
        b["cover_local"] = ""
        return
    ext = os.path.splitext(urlsplit(cover).path)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"
    name = f"{m.group(1)}{ext}"
    dest = IMG_DIR / name
    if not valid_local_image(dest):
        tmp = IMG_DIR / f"{name}.part"
        try:
            resp = img_session.get(cover, timeout=30)
            if resp.status_code == 200 and len(resp.content) > 500 and is_image_bytes(resp.content[:16]):
                tmp.write_bytes(resp.content)
                os.replace(str(tmp), str(dest))
            else:
                print(f"  封面下载失败: {name} HTTP {resp.status_code}", file=sys.stderr)
        except Exception as e:
            print(f"  封面下载异常: {name}: {e}", file=sys.stderr)
        finally:
            if tmp.exists():
                tmp.unlink()
        time.sleep(0.2)
    b["cover_local"] = f"/images/books/{name}" if valid_local_image(dest) else ""


def main():
    warmup()
    books, seen = [], set()
    for start in range(0, MAX_BOOKS, PAGE_SIZE):
        url = (f"https://book.douban.com/people/{USER}/collect"
               f"?start={start}&sort=time&rating=all&filter=all&mode=grid")
        r = session.get(url, timeout=30)
        ensure_ok(r, f"collect start={start}")
        page_items = parse_page(r.text)
        if start == 0 and not page_items:
            raise RuntimeError("第一页未解析到任何书目，可能被反爬拦截或页面结构已变")
        for b in page_items:
            if b["url"] in seen:
                continue
            seen.add(b["url"])
            books.append(b)
        print(f"  start={start}: +{len(page_items)} (total {len(books)})", flush=True)
        if len(page_items) < PAGE_SIZE:
            break
        time.sleep(1.2)

    if not books:
        raise RuntimeError("抓取结果为空，拒绝覆盖旧书单")
    if OUT_JSON.exists():
        try:
            old_count = len(json.loads(OUT_JSON.read_text(encoding="utf-8")))
        except Exception:
            old_count = 0
        if old_count and len(books) < max(1, int(old_count * 0.5)):
            raise RuntimeError(f"抓取数量 {len(books)} 远少于原数量 {old_count}，疑似部分被拦截，拒绝覆盖")

    # 书评（长评）：按书目挂到对应条目上
    reviews = fetch_reviews()
    for b in books:
        rv = reviews.get(b["url"])
        if rv:
            b.update(rv)
    print(f"  书评 {len(reviews)} 条，匹配 {sum(1 for b in books if b.get('review_url'))} 本", flush=True)

    # 下载封面
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    for b in books:
        download_cover(b)
    ok_covers = sum(1 for b in books if b["cover_local"])
    expected = {os.path.basename(b["cover_local"]) for b in books if b["cover_local"]}

    # 先原子写入 books.json，再清理不再引用的旧封面
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    tmp_json = OUT_JSON.with_suffix(".json.tmp")
    tmp_json.write_text(json.dumps(books, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(str(tmp_json), str(OUT_JSON))

    removed = 0
    for f in IMG_DIR.iterdir():
        if not f.is_file() or f.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
            continue
        if f.name in expected:
            continue
        # 清理旧的 001.jpg 顺序编号封面；书目封面齐全时也顺带清理已移除书目的孤儿封面
        if re.fullmatch(r"\d{3}\.(jpg|jpeg|png|webp)", f.name) or ok_covers >= len(books) * 0.95:
            f.unlink()
            removed += 1
    print(f"saved {len(books)} books ({ok_covers} local covers, removed {removed} stale) -> {OUT_JSON}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"抓取失败，保留原 data/books.json 不变: {e}", file=sys.stderr)
        sys.exit(1)
