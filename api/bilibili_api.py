import json
import time
import logging
import random
import re
from typing import Dict, Any, Tuple, Optional
import requests

from .crypto import sign_and_generate_url, bvid_to_avid, avid_to_bvid

# 基础请求头
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 Edg/125.0.0.0"
ORIGIN = "https://www.bilibili.com"
HOST = "https://www.bilibili.com"

logger = logging.getLogger(__name__)


def sanitize_filename(filename: str) -> str:
    """清理文件名"""
    # 替换文件名中不允许的字符
    invalid_chars = r'<>:"/\|?*'
    for char in invalid_chars:
        filename = filename.replace(char, "_")

    # 截断文件名长度，防止过长
    if len(filename) > 100:
        filename = filename[:97] + "..."

    return filename


def extract_title_from_dirname(dirname: str) -> str:
    """从目录名称中提取视频标题

    格式: BV号_标题 或 EP号_标题

    Args:
        dirname: 目录名称

    Returns:
        提取出的标题，如果无法提取则返回空字符串
    """
    parts = dirname.split("_", 1)
    if len(parts) > 1 and parts[0].startswith(("BV", "EP", "OP")):
        return parts[1]
    return ""


def get_dir_name(identifier: str, title: str) -> str:
    """根据标识符和标题生成目录名

    Args:
        identifier: 视频标识符（BV号或EP号）
        title: 视频标题

    Returns:
        格式化后的目录名
    """
    safe_title = sanitize_filename(title)
    return f"{identifier}_{safe_title}"


def parse_bilibili_url(url: str) -> Tuple[str, str]:
    """解析B站URL，返回类型和标识符

    Args:
        url: B站URL或标识符

    Returns:
        tuple: (content_type, identifier)
            content_type: 'video', 'bangumi', 'season' 或 'opus'
            identifier: BV号、EP号、SS号或OP号
    """
    url = url.strip()

    # 短链接先解析重定向
    if "b23.tv" in url:
        try:
            resolved = requests.head(
                url,
                allow_redirects=True,
                headers={"User-Agent": USER_AGENT},
                timeout=10,
            )
            if resolved.url:
                logger.info(f"短链接 {url} 重定向到 {resolved.url}")
                url = resolved.url
        except Exception as e:
            logger.warning(f"解析短链接 {url} 失败: {e}")

    # 视频链接模式
    video_patterns = [
        r"bilibili\.com/video/([A-Za-z0-9]+)",
        r"b23\.tv/([A-Za-z0-9]+)",
    ]

    # 番剧剧集链接模式
    bangumi_patterns = [
        r"bilibili\.com/bangumi/play/ep(\d+)",
        r"bilibili\.com/bangumi/play/ss\d+.*ep(\d+)",
    ]

    # 番剧季度链接模式
    season_patterns = [
        r"bilibili\.com/bangumi/play/ss(\d+)",
    ]

    # 动态（图文）链接模式
    dynamic_patterns = [
        r"bilibili\.com/opus/(\d+)",
        r"t\.bilibili\.com/(\d+)",
        r"bilibili\.com/dynamic/(\d+)",
    ]

    # 检查动态链接
    for pattern in dynamic_patterns:
        match = re.search(pattern, url)
        if match:
            return "opus", f"OP{match.group(1)}"

    # 检查视频链接
    for pattern in video_patterns:
        match = re.search(pattern, url)
        if match:
            identifier = match.group(1)
            if identifier.startswith("BV"):
                return "video", identifier

    # 检查番剧剧集链接
    for pattern in bangumi_patterns:
        match = re.search(pattern, url)
        if match:
            ep_id = match.group(1)
            return "bangumi", f"EP{ep_id}"

    # 检查番剧季度链接
    for pattern in season_patterns:
        match = re.search(pattern, url)
        if match:
            season_id = match.group(1)
            return "season", f"SS{season_id}"

    # 如果都不匹配，尝试直接判断输入格式
    if url.startswith("BV"):
        return "video", url
    elif url.startswith("EP") or url.startswith("ep"):
        ep_id = url.replace("EP", "").replace("ep", "")
        return "bangumi", f"EP{ep_id}"
    elif url.startswith("SS") or url.startswith("ss"):
        season_id = url.replace("SS", "").replace("ss", "")
        return "season", f"SS{season_id}"
    elif url.startswith("OP") or url.startswith("op"):
        opus_id = url[2:]
        if opus_id.isdigit():
            return "opus", f"OP{opus_id}"
    elif url.isdigit():
        return "opus", f"OP{url}"

    raise ValueError(
        f"无法识别的B站链接格式: {url}\n"
        "支持格式：\n"
        "• BV号\n"
        "• EP号（如：EP123456）\n"
        "• SS号（如：SS12345）\n"
        "• OP号（如：OP1273491978361765937）\n"
        "• 完整链接（视频/番剧/动态）"
    )


def extract_season_id(identifier: str) -> str:
    """从SS标识符中提取数字ID"""
    if identifier.startswith("SS"):
        return identifier[2:]
    return identifier


def extract_ep_id(identifier: str) -> str:
    """从EP标识符中提取数字ID"""
    if identifier.startswith("EP"):
        return identifier[2:]
    return identifier


def extract_opus_id(identifier: str) -> str:
    """从OP标识符中提取数字ID"""
    if identifier.startswith("OP"):
        return identifier[2:]
    return identifier


class BilibiliAPI:
    """B站API接口封装"""

    def __init__(self, cookie: str = ""):
        """初始化B站API"""
        self.cookie = cookie
        # 统一的请求会话
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Origin": ORIGIN,
                "Referer": ORIGIN,
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Accept-Encoding": "gzip, deflate, br",
                "Connection": "keep-alive",
                "Sec-Fetch-Site": "same-site",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Dest": "empty",
            }
        )
        if cookie:
            self.session.headers["Cookie"] = cookie

    def sleep_between_requests(self, request_type="normal"):
        """
        在请求之间添加延迟，减轻API负担，避免频繁请求导致的封禁

        Args:
            request_type: 请求类型：
                - "normal": 普通请求
                - "retry": 重试请求

        Returns:
            实际延迟的时间（秒）
        """
        from config import Config

        config = Config()

        if request_type == "normal":
            min_delay = config.get("request_delay_min", 1.0)
            max_delay = config.get("request_delay_max", 2.0)
            delay = min_delay + random.random() * (max_delay - min_delay)
        else:  # retry
            delay = config.get("request_retry_delay", 5.0)

        logger.debug(f"请求延迟: {delay:.2f}秒 ({request_type})")
        time.sleep(delay)
        return delay

    def fetch_bangumi_episode_info(self, ep_id: str) -> Dict[str, Any]:
        """获取番剧剧集信息

        Args:
            ep_id: 剧集ID（数字）

        Returns:
            包含剧集信息的字典，包括aid等
        """
        self.sleep_between_requests()

        url = f"https://api.bilibili.com/pgc/view/web/season"
        params = {"ep_id": ep_id}

        try:
            headers = {
                "Referer": f"https://www.bilibili.com/bangumi/play/ep{ep_id}",
            }

            response = self.session.get(url, params=params, headers=headers, timeout=10)
            logger.info(f"获取番剧剧集信息的状态码: {response.status_code}")

            response.raise_for_status()
            data = response.json()

            if data.get("code") != 0:
                logger.error(f"获取番剧剧集信息失败: {data}")
                return {
                    "code": -1,
                    "message": data.get("message", "未知错误"),
                    "data": {},
                }

            # 从返回的episodes中找到对应的episode
            episodes = data.get("result", {}).get("episodes", [])
            current_episode = None

            for ep in episodes:
                if str(ep.get("id")) == str(ep_id):
                    current_episode = ep
                    break

            if not current_episode:
                logger.error(f"未找到EP{ep_id}的信息")
                return {"code": -1, "message": "未找到对应剧集", "data": {}}

            # 构造类似视频信息的返回格式
            result = {
                "code": 0,
                "data": {
                    "aid": current_episode.get("aid"),
                    "bvid": current_episode.get("bvid", ""),
                    "title": current_episode.get("long_title")
                    or current_episode.get("share_copy", ""),
                    "desc": current_episode.get("desc", ""),
                    "owner": {
                        "mid": data.get("result", {}).get("up_info", {}).get("mid", 0),
                        "name": data.get("result", {})
                        .get("up_info", {})
                        .get("uname", ""),
                    },
                    "stat": current_episode.get("stat", {}),
                    "ep_id": ep_id,
                    "season_id": data.get("result", {}).get("season_id"),
                    "series_title": data.get("result", {}).get("title", ""),
                },
            }

            logger.info(f"成功获取番剧EP{ep_id}信息: {result['data']['title']}")
            return result

        except Exception as e:
            logger.error(f"获取番剧剧集信息出错: {e}")
            return {"code": -1, "message": str(e), "data": {}}

    def fetch_bangumi_season_info(self, season_id: str) -> Dict[str, Any]:
        """获取番剧季度信息

        Args:
            season_id: 季度ID（数字）

        Returns:
            包含季度信息的字典，包括第一集的aid等
        """
        self.sleep_between_requests()

        url = f"https://api.bilibili.com/pgc/view/web/season"
        params = {"season_id": season_id}

        try:
            headers = {
                "Referer": f"https://www.bilibili.com/bangumi/play/ss{season_id}",
            }

            response = self.session.get(url, params=params, headers=headers, timeout=10)
            logger.info(f"获取番剧季度信息的状态码: {response.status_code}")

            response.raise_for_status()
            data = response.json()

            if data.get("code") != 0:
                logger.error(f"获取番剧季度信息失败: {data}")
                return {
                    "code": -1,
                    "message": data.get("message", "未知错误"),
                    "data": {},
                }

            # 从返回的episodes中获取第一集作为代表
            episodes = data.get("result", {}).get("episodes", [])
            if not episodes:
                logger.error(f"SS{season_id}没有找到剧集信息")
                return {"code": -1, "message": "未找到剧集", "data": {}}

            # 使用第一集的信息
            first_episode = episodes[0]

            # 构造类似视频信息的返回格式
            result = {
                "code": 0,
                "data": {
                    "aid": first_episode.get("aid"),
                    "bvid": first_episode.get("bvid", ""),
                    "title": data.get("result", {}).get("title", ""),  # 使用季度标题
                    "desc": data.get("result", {}).get("evaluate", ""),
                    "owner": {
                        "mid": data.get("result", {}).get("up_info", {}).get("mid", 0),
                        "name": data.get("result", {})
                        .get("up_info", {})
                        .get("uname", ""),
                    },
                    "stat": first_episode.get("stat", {}),
                    "season_id": season_id,
                    "ep_id": first_episode.get("id"),
                    "series_title": data.get("result", {}).get("title", ""),
                    "total_episodes": len(episodes),
                },
            }

            logger.info(
                f"成功获取番剧SS{season_id}信息: {result['data']['title']} (共{len(episodes)}集)"
            )
            return result

        except Exception as e:
            logger.error(f"获取番剧季度信息出错: {e}")
            return {"code": -1, "message": str(e), "data": {}}

    def ensure_buvid(self) -> str:
        """获取用于补充的 buvid Cookie 字符串

        部分接口（如动态详情）在没有 buvid 时会返回 -352 风控。
        注意：不能把 buvid 直接写入全局会话，否则动态评论区接口只会返回置顶评论。
        因此这里只返回 Cookie 片段，由调用方按需附加到单次请求。

        Returns:
            形如 "buvid3=...; buvid4=..." 的字符串，获取失败时返回空字符串
        """
        if getattr(self, "_buvid_cookie", None) is not None:
            return self._buvid_cookie

        self._buvid_cookie = ""

        existing = self.session.headers.get("Cookie", "")
        if "buvid3=" in existing:
            self._buvid_cookie = ""
            return self._buvid_cookie

        try:
            response = self.session.get(
                "https://api.bilibili.com/x/frontend/finger/spi", timeout=10
            )
            data = response.json()
            if data.get("code") != 0:
                logger.warning(f"获取 buvid 失败: {data.get('message', '未知错误')}")
                return self._buvid_cookie

            finger = data.get("data") or {}
            parts = []
            if finger.get("b_3"):
                parts.append(f"buvid3={finger['b_3']}")
            if finger.get("b_4"):
                parts.append(f"buvid4={finger['b_4']}")

            self._buvid_cookie = "; ".join(parts)
            logger.info("已获取 buvid3/buvid4")

        except Exception as e:
            logger.warning(f"获取 buvid 出错: {e}")

        return self._buvid_cookie

    def _cookie_with_buvid(self) -> str:
        """返回附加了 buvid 的 Cookie 字符串（用于单次请求）"""
        existing = self.session.headers.get("Cookie", "")
        if "buvid3=" in existing:
            return existing

        buvid = self.ensure_buvid()
        if not buvid:
            return existing

        parts = [p.strip() for p in existing.split(";") if p.strip()]
        parts.append(buvid)
        return "; ".join(parts)

    def _comment_cookie(self) -> str:
        """返回评论区接口使用的 Cookie（剔除 buvid）

        实测发现：请求中带有 buvid3/buvid4 时，评论区接口（WBI main）只会返回
        置顶的少量评论（通常 3 条）并直接标记 is_end，导致评论被静默截断；
        未登录或登录态失效时尤其明显。登录态正常时也不受影响，因此统一剔除。
        """
        cookie = self.session.headers.get("Cookie", "")
        if not cookie:
            return ""

        parts = [
            p.strip()
            for p in cookie.split(";")
            if p.strip() and not p.strip().startswith(("buvid3=", "buvid4="))
        ]
        return "; ".join(parts)

    def _comment_headers(self) -> Dict[str, str]:
        """返回评论区接口的请求头

        必须显式传入 Cookie 头（可能为空）以覆盖会话级请求头中的 buvid，
        否则评论区会被截断，见 _comment_cookie 说明。
        """
        return {"Cookie": self._comment_cookie()}

    @staticmethod
    def _parse_opus_detail_item(item: Dict[str, Any], opus_id: str) -> Dict[str, Any]:
        """解析动态详情接口返回的 item，兼容 opus/detail 与 v1/detail 两种结构"""
        basic = item.get("basic") or {}
        modules = item.get("modules") or []

        # v1/detail 的 modules 是字典，opus/detail 的 modules 是列表
        if isinstance(modules, dict):
            author = modules.get("module_author") or {}
            dynamic = modules.get("module_dynamic") or {}
            stat = modules.get("module_stat") or {}
        else:
            author = {}
            dynamic = {}
            stat = {}
            content = {}
            for module in modules:
                if module.get("module_author"):
                    author = module["module_author"]
                if module.get("module_dynamic"):
                    dynamic = module["module_dynamic"]
                if module.get("module_stat"):
                    stat = module["module_stat"]
                if module.get("module_content"):
                    content = module["module_content"]

            # opus/detail 的正文在 module_content 中，转换为统一的 desc 结构
            text_parts = []
            pictures = []
            for paragraph in content.get("paragraphs") or []:
                text_node = paragraph.get("text") or {}
                for node in text_node.get("nodes") or []:
                    word = node.get("word") or {}
                    if word.get("words"):
                        text_parts.append(word["words"])
                pic_node = paragraph.get("pic") or {}
                for pic in pic_node.get("pics") or []:
                    if pic.get("url"):
                        pictures.append(pic["url"])

            dynamic = {
                "desc": {"text": "".join(text_parts).strip()},
                "major": {"draw": {"items": [{"src": url} for url in pictures]}},
            }

        # 提取正文文本
        desc = ((dynamic.get("desc") or {}).get("text") or "").strip()

        # 提取图片
        pictures = []
        major = dynamic.get("major") or {}
        draw = major.get("draw") or {}
        for pic in draw.get("items") or []:
            if pic.get("src"):
                pictures.append(pic["src"])
        opus_major = major.get("opus") or {}
        for pic in opus_major.get("pics") or []:
            if pic.get("url"):
                pictures.append(pic["url"])

        # 生成标题：优先使用正文首行，否则使用 UP 主名称
        title = ""
        if desc:
            title = desc.splitlines()[0].strip()
        if not title:
            title = f"{author.get('name', '')}的动态"

        comment_type = basic.get("comment_type") or 11
        oid = basic.get("comment_id_str") or basic.get("rid_str") or ""

        stat_dict = {
            "comment": (stat.get("comment") or {}).get("count", 0),
            "like": (stat.get("like") or {}).get("count", 0),
            "forward": (stat.get("forward") or {}).get("count", 0),
        }

        return {
            "aid": int(oid) if str(oid).isdigit() else 0,
            "oid": oid,
            "comment_type": comment_type,
            "dynamic_type": item.get("type", ""),
            "bvid": f"OP{opus_id}",
            "title": title,
            "desc": desc,
            "owner": {
                "mid": author.get("mid", 0),
                "name": author.get("name", ""),
            },
            "stat": stat_dict,
            "pics": pictures,
            "opus_id": opus_id,
            "pub_ts": author.get("pub_ts", ""),
        }

    def fetch_opus_info(self, opus_id: str) -> Dict[str, Any]:
        """获取动态（图文）信息

        Args:
            opus_id: 动态ID（数字）

        Returns:
            与视频信息结构类似的内容信息字典，额外包含 oid、comment_type 等字段
        """
        self.sleep_between_requests()

        # 计算本地时区偏移（东八区为 -480）
        try:
            timezone_offset = -int(time.timezone / 60) if time.timezone else 0
            if time.localtime().tm_isdst and time.daylight:
                timezone_offset = -int(time.altzone / 60)
        except Exception:
            timezone_offset = -480

        headers = {
            "Referer": f"https://www.bilibili.com/opus/{opus_id}",
        }

        cookie = self._cookie_with_buvid()
        if cookie:
            headers["Cookie"] = cookie

        # 优先使用通用详情接口，兼容转发/专栏等动态类型
        endpoints = [
            "https://api.bilibili.com/x/polymer/web-dynamic/v1/detail",
            "https://api.bilibili.com/x/polymer/web-dynamic/v1/opus/detail",
        ]
        params = {"id": opus_id, "timezone_offset": timezone_offset}

        last_error = "未知错误"
        for url in endpoints:
            try:
                response = self.session.get(
                    url, params=params, headers=headers, timeout=10
                )
                logger.info(
                    f"获取动态信息的状态码: {response.status_code} ({url})"
                )

                response.raise_for_status()
                data = response.json()

                if data.get("code") != 0:
                    last_error = data.get("message", "未知错误")
                    logger.warning(f"动态详情接口返回错误: {data}")
                    continue

                item = (data.get("data") or {}).get("item") or {}
                if not item:
                    last_error = "动态不存在或已被删除"
                    continue

                result = {
                    "code": 0,
                    "data": self._parse_opus_detail_item(item, opus_id),
                }

                logger.info(
                    f"成功获取动态 OP{opus_id} 信息: {result['data']['title']}"
                )
                return result

            except Exception as e:
                last_error = str(e)
                logger.warning(f"获取动态信息出错 ({url}): {e}")

        logger.error(f"获取动态信息失败: {last_error}")
        return {"code": -1, "message": last_error, "data": {}}

    def fetch_content_info(self, identifier: str, content_type: str = None) -> Dict[str, Any]:
        """统一的内容信息获取接口

        Args:
            identifier: 内容标识符（BV号、EP号、SS号或OP号）
            content_type: 内容类型（'video'、'bangumi'、'season'或'opus'），如果不提供会自动判断

        Returns:
            内容信息字典
        """
        if content_type is None:
            if identifier.startswith('BV'):
                content_type = 'video'
            elif identifier.startswith('EP'):
                content_type = 'bangumi'
            elif identifier.startswith('SS'):
                content_type = 'season'
            elif identifier.startswith('OP'):
                content_type = 'opus'
            else:
                return {"code": -1, "message": "无法识别的标识符格式", "data": {}}

        if content_type == 'video':
            return self.fetch_video_info(identifier)
        elif content_type == 'bangumi':
            ep_id = extract_ep_id(identifier)
            return self.fetch_bangumi_episode_info(ep_id)
        elif content_type == 'season':
            season_id = extract_season_id(identifier)
            return self.fetch_bangumi_season_info(season_id)
        elif content_type == 'opus':
            opus_id = extract_opus_id(identifier)
            return self.fetch_opus_info(opus_id)
        else:
            return {"code": -1, "message": "不支持的内容类型", "data": {}}

    def fetch_comment_count(self, oid: str, comment_type: int = 1) -> int:
        """获取评论总数"""
        url = f"https://api.bilibili.com/x/v2/reply/count?type={comment_type}&oid={oid}"

        try:
            # 请求前添加延迟
            self.sleep_between_requests()

            logger.info(f"请求评论总数 URL: {url}")
            logger.info(f"当前Cookie长度: {len(self.cookie) if self.cookie else 0}")

            # 检查内容是否已经被自动解压缩
            headers = self._comment_headers()
            response = self.session.get(url, headers=headers, timeout=10)

            logger.info(f"API请求响应状态码: {response.status_code}")
            content_encoding = response.headers.get("Content-Encoding", "none").lower()
            logger.info(f"响应头Content-Encoding: {content_encoding}")

            response.raise_for_status()

            # 检查内容是否已经是有效JSON
            raw_content = response.content
            try:
                # 先尝试直接解析，可能requests已经自动解压缩了
                text_content = raw_content.decode("utf-8")
                if text_content.strip().startswith(
                    "{"
                ) or text_content.strip().startswith("["):
                    logger.info("内容已经是有效的JSON格式，无需手动解压缩")
                else:
                    raise ValueError("不是有效JSON，需要手动解压缩")
            except (UnicodeDecodeError, ValueError):
                # 如果不是有效JSON，则进行手动解压缩
                logger.info(f"需要手动解压缩，编码格式: {content_encoding}")
                if content_encoding == "gzip":
                    import gzip

                    text_content = gzip.decompress(raw_content).decode("utf-8")
                elif content_encoding == "deflate":
                    import zlib

                    text_content = zlib.decompress(raw_content).decode("utf-8")
                elif content_encoding == "br":
                    import brotli

                    text_content = brotli.decompress(raw_content).decode("utf-8")
                else:
                    text_content = response.text

            logger.info(f"最终内容预览: {text_content[:200]}...")

            # 解析JSON
            import json

            data = json.loads(text_content)

            logger.info(f"API响应解析成功，code: {data.get('code', 'unknown')}")

            if data.get("code") != 0:
                logger.error(f"获取评论总数失败，API返回: {data}")
                return 0

            count = data.get("data", {}).get("count", 0)
            logger.info(f"成功获取评论总数: {count}")
            return count

        except Exception as e:
            logger.error(f"获取评论总数出错: {e}")
            import traceback

            logger.error(f"详细堆栈: {traceback.format_exc()}")
            return 0

    def fetch_video_info(self, bvid: str) -> Dict[str, Any]:
        """获取单个视频的详细信息，包括标题"""
        # 请求前添加延迟
        self.sleep_between_requests()

        # 构建URL
        url = f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}"

        try:
            # 设置特定的请求头
            headers = {
                "Referer": f"https://www.bilibili.com/video/{bvid}",
            }

            # 发送请求
            response = self.session.get(url, headers=headers, timeout=10)
            logger.info(f"获取视频信息的状态码: {response.status_code}")

            response.raise_for_status()
            data = response.json()

            if data.get("code") != 0:
                logger.error(f"获取视频信息失败: {data}")
                return {
                    "code": -1,
                    "message": data.get("message", "未知错误"),
                    "data": {},
                }

            return data

        except Exception as e:
            logger.error(f"获取视频信息出错: {e}")
            return {"code": -1, "message": str(e), "data": {}}

    def fetch_comments(
        self,
        oid: str,
        next_page: int,
        order: int,
        offset_str: str = "",
        comment_type: int = 1,
    ) -> Dict[str, Any]:
        """获取评论列表

        Args:
            oid: 评论区ID（视频/番剧为AID，动态为comment_id_str）
            next_page: 页码（旧接口使用）
            order: 排序方式
            offset_str: 分页offset（新接口使用）
            comment_type: 评论区类型，1为视频，11为动态，12为专栏等
        """
        # 请求前添加延迟
        self.sleep_between_requests()

        # 评论区请求使用剔除 buvid 后的 Cookie（见 _comment_headers 说明）
        req_headers = self._comment_headers()

        # 构建请求参数
        if offset_str == "":
            fmt_offset_str = '{"offset":""}'
        else:
            fmt_offset_str = f'{{"offset":{json.dumps(offset_str)}}}'

        # 动态等类型的评论区不支持旧接口翻页，直接使用 WBI 接口
        if comment_type == 1:
            # 构建URL - 优先使用旧接口
            params = {
                "oid": oid,
                "type": str(comment_type),
                "pn": str(next_page),
                "sort": str(order),
            }
            url = "https://api.bilibili.com/x/v2/reply?" + "&".join(
                [f"{k}={v}" for k, v in params.items()]
            )

            logger.info(f"获取评论列表: {url}")

            try:
                response = self.session.get(url, headers=req_headers, timeout=10)
                logger.info(f"获取评论列表的状态码: {response.status_code}")

                if response.status_code == 200:
                    data = response.json()
                    logger.debug(f"评论接口请求成功: {data.get('code')}")
                    return data
                else:
                    logger.error(
                        f"评论接口请求失败: {response.status_code} - {response.text[:200]}"
                    )

            except Exception as e:
                logger.error(f"获取评论列表出错: {e}")

        # 如果旧接口失败，尝试新接口
        try:
            # 请求前添加延迟
            if comment_type == 1:
                self.sleep_between_requests("retry")

            # 构建新接口URL
            # 动态等评论区使用 mode 区分排序：2 按时间，3 按热度
            mode = "3" if order != 0 else "2"
            wbi_params = {
                "oid": oid,
                "type": str(comment_type),
                "mode": mode,
                "plat": "1",
                "web_location": "1315875",
                "pagination_str": fmt_offset_str,
            }
            wbi_url = "https://api.bilibili.com/x/v2/reply/wbi/main?" + "&".join(
                [f"{k}={v}" for k, v in wbi_params.items()]
            )

            logger.info(f"尝试使用WBI接口获取评论: {wbi_url}")

            signed_url = sign_and_generate_url(wbi_url, self.cookie)
            response = self.session.get(signed_url, headers=req_headers, timeout=10)
            response.raise_for_status()
            return response.json()

        except Exception as e:
            logger.error(f"WBI接口获取评论列表出错: {e}")
            return {"code": -1, "message": str(e), "data": {"replies": []}}

    def fetch_sub_comments(
        self, oid: str, rpid: int, next_page: int, comment_type: int = 1
    ) -> Dict[str, Any]:
        """获取子评论"""
        # 请求前添加延迟
        self.sleep_between_requests()

        # 构建URL
        params = {
            "oid": oid,
            "type": str(comment_type),
            "root": str(rpid),
            "ps": "20",
            "pn": str(next_page),
        }
        url = "https://api.bilibili.com/x/v2/reply/reply?" + "&".join(
            [f"{k}={v}" for k, v in params.items()]
        )

        req_headers = self._comment_headers()

        try:
            signed_url = sign_and_generate_url(url, self.cookie)
            response = self.session.get(signed_url, headers=req_headers, timeout=10)
            response.raise_for_status()
            return response.json()

        except Exception as e:
            logger.error(f"获取子评论出错: {e}")

            # 失败重试前添加延迟
            self.sleep_between_requests("retry")

            return {"code": -1, "message": str(e), "data": {"replies": []}}

    def fetch_video_list(self, mid: int, page: int, order: str) -> Dict[str, Any]:
        """获取UP主视频列表"""
        # 请求前添加延迟
        self.sleep_between_requests()

        # 构建URL
        params = {
            "mid": str(mid),
            "order": order,
            "platform": "web",
            "pn": str(page),
            "ps": "30",
            "tid": "0",
        }
        url = "https://api.bilibili.com/x/space/wbi/arc/search?" + "&".join(
            [f"{k}={v}" for k, v in params.items()]
        )

        try:
            # 添加完整的请求头
            headers = {
                "Referer": f"https://space.bilibili.com/{mid}/video",
            }

            logger.info(f"获取UP主 {mid} 的视频列表: 页码={page}, 排序={order}")
            signed_url = sign_and_generate_url(url, self.cookie)
            response = self.session.get(signed_url, headers=headers, timeout=10)

            logger.info(f"获取视频列表的状态码: {response.status_code}")
            response.raise_for_status()

            data = response.json()
            if data.get("code") != 0:
                logger.error(f"获取UP主视频列表失败: {data.get('message', '未知错误')}")

            return data

        except Exception as e:
            logger.error(f"获取UP主视频列表出错: {e}")
            return {"code": -1, "message": str(e), "data": {"list": {"vlist": []}}}
