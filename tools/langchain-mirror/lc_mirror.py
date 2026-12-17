#!/usr/bin/env python3
"""抓取 https://www.langchain.com/langchain 为本地静态镜像。

用法：
    python tools/langchain-mirror/lc_mirror.py              # 抓取/更新到 dist/
    python tools/langchain-mirror/lc_mirror.py --out dist   # 指定输出目录

之后由部署步骤（deploy/deploy-langchain.sh）上传到 aliyun:/opt/langchain。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import time
import urllib.parse
import urllib.request

TARGET = "https://www.langchain.com/langchain"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# 第三方追踪 / 营销脚本：不镜像
BLOCK_HOSTS = {
    "plausible.io",
    "cdn.intellimize.co",
    "api.intellimize.co",
    "log.intellimize.co",
    "js.qualified.com",
    "hubspotonwebflow.com",
    "www.bugherd.com",
    "bugherd.com",
    "google-analytics.com",
    "googletagmanager.com",
    "js.navattic.com",
    "ajax.googleapis.com",  # webfont.js：字体改为 CSS 本地
}
# 允许镜像的第三方脚本源（页面运行必需）
ALLOW_HOSTS = {
    "d3e54v103j8qbb.cloudfront.net",
    "cdn.jsdelivr.net",
    "unpkg.com",
    "cdn.prod.website-files.com",
    "cdn.prod.website-files.net",
}

ASSET_EXT = re.compile(
    r"\.(?:css|js|mjs|woff2?|ttf|otf|eot|png|jpe?g|svg|webp|avif|gif|ico|mp4|webm|json|xml|txt)(?:$|[?#])",
    re.I,
)

CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)([^'\"()]+)\1\s*\)", re.I)
CSS_IMPORT_RE = re.compile(r"@import\s+(?:url\()?\s*['\"]([^'\"]+)['\"]", re.I)


def fetch(url: str, timeout: int = 30) -> tuple[int, bytes, dict]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": TARGET,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read() if exc.fp else b"", dict(exc.headers)
    except Exception:
        return 0, b"", {}


def host_of(url: str) -> str:
    return urllib.parse.urlparse(url).hostname or ""


def local_path_for(url: str, out_dir: str) -> str:
    parsed = urllib.parse.urlparse(url)
    path = parsed.path or "/"
    if path.endswith("/"):
        path = path + "index"
    safe = urllib.parse.unquote(path).lstrip("/").replace("..", "_")
    # 文件名不含空格/百分号，避免 Caddy 二次解码把 %20 弄丢
    safe = safe.replace(" ", "_").replace("%", "_").replace("[", "_").replace("]", "_")
    # 保留扩展名，非扩展名资源加后缀
    root, ext = os.path.splitext(safe)
    if not ext:
        safe = safe + ".bin"
    rel = os.path.join("assets", host_of(url), safe)
    return rel.replace("\\", "/")


class Mirror:
    def __init__(self, out_dir: str) -> None:
        self.out = out_dir
        self.done: dict[str, bool] = {}
        self.count = 0
        self.failed: list[str] = []
        self.rewrites: dict[str, str] = {}

    # ---------- 通用资源下载 ----------
    def asset(self, url: str) -> str | None:
        """下载一个外链资源，返回本地相对 URL（相对页面根）或 None（应外链保留）。"""
        url = self.normalize(url)
        if url in self.done:
            return self.local_url(url)
        host = host_of(url)
        if not host:
            return None
        if host in BLOCK_HOSTS:
            self.done[url] = True
            return None
        if host not in ALLOW_HOSTS and not host.endswith("website-files.com") and not host.endswith("website-files.net"):
            # 未列入白名单的第三方：保留外链（页面可能仍需要）
            return None
        # 裸域名 rel=preconnect 没有实际资源可取，直接忽略
        if urllib.parse.urlparse(url).path in ("", "/") and not urllib.parse.urlparse(url).query:
            self.done[url] = True
            return None

        rel = local_path_for(url, self.out)
        code, data, headers = fetch(url)
        if code != 200 and not os.path.splitext(urllib.parse.urlparse(url).path)[1]:
            # 无扩展名的第三方脚本（如 unpkg.com/split-type）补 .js 重试
            alt_url = url + ".js"
            code, data, headers = fetch(alt_url)
            if code == 200 and data:
                url = alt_url
                rel = local_path_for(url, self.out)
                if not rel.endswith(".js"):
                    rel = rel[:-4] + ".js"
        if code != 200 or not data:
            if code == 404:
                pass
            self.failed.append(f"{code} {url}")
            return None
        target = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if rel.endswith((".css",)):
            text = data.decode("utf-8", "ignore")
            text = self.rewrite_css(text, url)
            data = text.encode("utf-8")
        with open(target, "wb") as fh:
            fh.write(data)
        self.done[url] = True
        self.count += 1
        return self.local_url(url)

    @staticmethod
    def normalize(url: str) -> str:
        return html_unescape(url.strip())

    def local_url(self, url: str) -> str:
        return "./" + local_path_for(url, self.out)

    def rewrite_css(self, text: str, css_url: str) -> str:
        base = css_url

        def rep(match: re.Match) -> str:
            raw = match.group(2).strip()
            if raw.startswith("data:") or raw.startswith("#"):
                return match.group(0)
            absolute = urllib.parse.urljoin(base, raw)
            local = self.asset(absolute)
            if local:
                return match.group(0).replace(raw, local)
            return match.group(0)

        # 带转义括号的 url(...)（如 url(.../foo\(1\).png)）需要单独匹配
        def rep_escaped(match: re.Match) -> str:
            raw = match.group(1).strip().strip('"').strip("'")
            unescaped = raw.replace("\\(", "(").replace("\\)", ")")
            if unescaped.startswith("data:") or unescaped.startswith("#"):
                return match.group(0)
            absolute = urllib.parse.urljoin(base, unescaped)
            local = self.asset(absolute)
            if local:
                # 用 URL 编码后的本地路径替换（括号编码为 %28 %29）
                return match.group(0).replace(raw, local.replace("(", "%28").replace(")", "%29"))
            return match.group(0)

        text = CSS_URL_RE.sub(rep, text)
        def _escaped(match: re.Match) -> str:
            inner = match.group(1)
            if "\\(" not in inner and "\\)" not in inner:
                return match.group(0)
            return rep_escaped(match)
        # 兜底：任何残留的外链 url(https://...)（含转义括号）直接替换为本地路径
        def _ext_asset(match: re.Match, base_url: str) -> str:
            raw = match.group(0).rstrip("\\")
            local = self.asset(raw)
            return local if local else match.group(0)
        text = re.sub(r"url\(([^)]*\\[()][^)]*)\)", _escaped, text)
        text = re.sub(r"https://cdn\.prod\.website-files\.com/[^)\\s]+", lambda m: _ext_asset(m, base), text)
        text = CSS_IMPORT_RE.sub(lambda m: m.group(0).replace(m.group(1), self.asset(urllib.parse.urljoin(base, m.group(1))) or m.group(1)), text)
        return text

    # ---------- HTML 处理 ----------
    def page(self) -> None:
        code, data, headers = fetch(TARGET)
        if code != 200:
            print("page fetch failed:", code, file=sys.stderr)
            sys.exit(1)
        html = data.decode("utf-8", "ignore")
        # 去掉 charset 里可能触发的重编码问题不处理
        # 1) 移除追踪/营销 <script> 标签（src 在黑名单）
        def script_filter(match: re.Match) -> str:
            tag = match.group(0)
            src_m = re.search(r'src=["\']([^"\']+)["\']', tag)
            if src_m:
                src = html_unescape(src_m.group(1))
                host = host_of(src)
                if host in BLOCK_HOSTS:
                    return ""
                if host and host not in ALLOW_HOSTS and not host.endswith("website-files.com") and not host.endswith("website-files.net"):
                    return ""
                local = self.asset(urllib.parse.urljoin(TARGET, src))
                if local:
                    return tag.replace(src_m.group(1), local)
                return ""
            body = re.search(r">(.*?)</script>", tag, re.S)
            if body and is_tracking_inline(body.group(1)):
                return ""
            return tag

        html = re.sub(r"<script\b[^>]*>.*?</script>", script_filter, html, flags=re.S | re.I)
        # 2) 移除追踪 <link>（preload/preconnect 到黑名单域）
        def link_filter(match: re.Match) -> str:
            tag = match.group(0)
            href_m = re.search(r'href=["\']([^"\']+)["\']', tag)
            if href_m:
                href = html_unescape(href_m.group(1))
                host = host_of(href)
                if host in BLOCK_HOSTS:
                    return ""
                if 'rel="preconnect"' in tag.lower() and (
                    host in {"fonts.googleapis.com", "fonts.gstatic.com"}
                    or host.endswith("website-files.com")
                    or host.endswith("website-files.net")
                ):
                    return ""
            return tag

        html = re.sub(r"<link\b[^>]*>", link_filter, html, flags=re.I)
        # 2.5) 内联 <style> 中的 url(...) 资源也本地化
        def style_filter(match: re.Match) -> str:
            body = match.group(2)
            def css_rep(cm: re.Match) -> str:
                raw = cm.group(2).strip()
                if raw.startswith("data:") or raw.startswith("#"):
                    return cm.group(0)
                absolute = urllib.parse.urljoin(TARGET, raw)
                local = self.asset(absolute)
                if local:
                    return cm.group(0).replace(raw, local)
                return cm.group(0)
            body = CSS_URL_RE.sub(css_rep, body)
            return match.group(1) + body + match.group(3)

        html = re.sub(r"(<style\b[^>]*>)(.*?)(</style>)", style_filter, html, flags=re.S | re.I)

        # 3) 改写其余外链资源（href / src / srcset / poster）
        def attr_rewrite(match: re.Match) -> str:
            attr, quote, value = match.group(1), match.group(2), match.group(3)
            if value.startswith("data:") or value.startswith("#") or value.startswith("mailto:") or value.startswith("tel:"):
                return match.group(0)
            if attr.lower() == "href" and value.startswith("#"):
                return match.group(0)
            absolute = urllib.parse.urljoin(TARGET, html_unescape(value))
            if host_of(absolute) not in ALLOW_HOSTS and not host_of(absolute).endswith("website-files.com") and not host_of(absolute).endswith("website-files.net"):
                return match.group(0)
            local = self.asset(absolute)
            if local:
                return f'{attr}={quote}{local}{quote}'
            return match.group(0)

        html = re.sub(r'\b(href|src|poster)=(["\'])([^"\']+)\2', attr_rewrite, html, flags=re.I)
        # 4) 重写 srcset（多个 URL）
        def srcset_rewrite(match: re.Match) -> str:
            quote = match.group(1)
            value = match.group(2)
            parts = []
            ok = True
            for chunk in value.split(","):
                chunk = chunk.strip()
                if not chunk:
                    continue
                bits = chunk.split()
                url = bits[0]
                absolute = urllib.parse.urljoin(TARGET, html_unescape(url))
                local = self.asset(absolute)
                if local:
                    bits[0] = local
                else:
                    ok = False
                parts.append(" ".join(bits))
            return f'srcset={quote}{", ".join(parts)}{quote}'

        html = re.sub(r'srcset=(["\'])([^"\']+)\1', srcset_rewrite, html, flags=re.I)
        # 4.5) 去掉 integrity 属性：本地化后原 SRI 会与本地文件不匹配导致资源被拒
        html = re.sub(r'\s+integrity=["\'][^"\']*["\']', "", html, flags=re.I)
        html = re.sub(r'\s+crossorigin=["\'][^"\']*["\']', "", html, flags=re.I)

        # 5) 去掉 canonical/alternate 指向原站
        html = re.sub(r'<link[^>]+rel="canonical"[^>]*>', "", html, flags=re.I)
        html = re.sub(r'<link[^>]+rel="alternate"[^>]*>', "", html, flags=re.I)
        # 6) 页面内链接指向原站（保留外链）
        # 6.5) 去掉 noscript 里的 GTM iframe 残留
        html = re.sub(r'<noscript>\s*<iframe[^>]*googletagmanager[^>]*>.*?</iframe>\s*</noscript>', "", html, flags=re.S | re.I)
        # 7) 注入镜像说明
        html = self.inject_mirror_note(html)
        os.makedirs(self.out, exist_ok=True)
        with open(os.path.join(self.out, "index.html"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(html)

    def inject_mirror_note(self, html: str) -> str:
        stamp = time.strftime("%Y-%m-%d %H:%M")
        note = (
            '<div style="position:fixed;left:0;right:0;bottom:0;z-index:2147483647;'
            'padding:4px 10px;font:11px/1.5 ui-sans-serif,sans-serif;color:#bbb;'
            'background:rgba(20,20,22,.72);text-align:center;pointer-events:none">'
            f'镜像快照 (LangChain) · 更新于 {stamp} · '
            '<a href="https://www.langchain.com/langchain" target="_blank" rel="noopener" '
            'style="color:#ddd;pointer-events:auto">原站链接</a>'
            '<span style="opacity:.75"> · 内容版权归 LangChain</span></div>'
        )
        html = html.replace("</body>", note + "</body>", 1)
        return html


def is_tracking_inline(body: str) -> bool:
    low = body.lower()
    needles = [
        "intellimize",
        "googletagmanager",
        "gtm.start",
        "qualified",
        "hubspot",
        "plausible",
        "bugherd",
        "webfont",
        "w['qualifiedobject']",
        "gtag(",
        "dataLayer",
    ]
    return any(n in low for n in needles)


def html_unescape(value: str) -> str:
    return (
        value.replace("&amp;", "&")
        .replace("&#x2F;", "/")
        .replace("&#47;", "/")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist"))
    args = parser.parse_args()
    mirror = Mirror(args.out)
    mirror.page()
    print(f"assets downloaded: {mirror.count}")
    if mirror.failed:
        print("failed:", len(mirror.failed))
        for item in mirror.failed[:20]:
            print("  ", item)


if __name__ == "__main__":
    main()