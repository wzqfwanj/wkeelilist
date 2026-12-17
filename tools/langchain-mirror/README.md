# LangChain 官网镜像

把 `https://www.langchain.com/langchain` 静态快照到本地，部署在
`https://wkeeli.cn/langchain/`（`/opt/langchain`，Caddy `handle_path /langchain/*`，
受全站 SSO 保护）。

> 这是第三方页面的快照：**内容版权归 LangChain**，可能滞后于原站。
> 页面底部有一条不显眼的标注「镜像快照 · 更新于 <时间> · 原站链接」。

## 用法

```bash
# 重新抓取（写入 tools/langchain-mirror/dist）
python tools/langchain-mirror/lc_mirror.py

# 部署到 aliyun（上传 dist 到 /opt/langchain 并 reload Caddy 无需）
deploy/deploy-langchain.sh
```

## 频率建议

- 手动按需更新即可；建议 **每 1~2 周** 跑一次（原站改版后旧镜像会逐步失效）
- 也可以加到本机/服务器定时任务（例如每周一次）；注意抓取过程约 1~2 分钟

## 做了什么

- 抓取首页 HTML，下载 CSS / JS / 图片 / 字体 / 视频等依赖到 `assets/<host>/...`
- 所有资源引用改写为本地相对路径 `./assets/...`
- 去掉第三方统计 / 营销脚本：`plausible`、`intellimize`、`qualified`、`hubspot`、
  `hermes`(bugherd)、`googletagmanager` 等；保留页面运行所需的 jQuery / GSAP /
  Webflow / finsweet / flowbase / SplitType
- 链接指向原站（在新标签打开）；`/langchain/` 之外的功能（下载、博客、文档）仍是原站
- 底部注入镜像说明与快照时间

## 校验

- `curl -u ... https://wkeeli.cn/langchain/` → 200
- 首页引用的本地资源全部 200（50/50，含 CSS 内部 85 个资源）
- 未登录访问 → 303 到 `/login`（与其它服务一致）

## 已修复的问题（2026-12-18）

- **integrity（SRI）**：原站 HTML 的 `integrity="sha384-…"` 在资源本地化后与本地文件不匹配，浏览器直接拒绝加载 CSS/JS（表现为导航叠字、无样式）。脚本现在移除所有 `integrity` / `crossorigin` 属性。
- **%20 / 空格文件名**：Caddy `try_files {path} /index.html` 二次解码 `%20` 失败后回退成 HTML（SVG 被当 HTML 返回，图片破图）。脚本现在把本地文件名里的空格、`%`、`[`、`]` 统一替换为 `_`。
- **CSS 带转义括号的 url()**：原站 CSS 里 `url(.../foo%20(1).png)` 带反斜杠转义，正则漏掉后变成外链被 CSP 拦截；脚本现在单独匹配并本地化，另有外链兜底替换。
- **验证结果**：首页 50/50 本地引用 200；CSS 内 92 个本地资源 200；1440 桌面与 375 手机截图正常，无横向溢出；无外链请求。
