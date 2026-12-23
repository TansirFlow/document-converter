from __future__ import annotations

from copy import deepcopy
from typing import Any

DEFAULT_BASE_URLS = {
    "mineru": "https://mineru.net",
    "paddle": "https://paddleocr.aistudio-app.com",
}

COMMON_LANGUAGES = [
    {"value": "ch", "label": "中文（简体）"},
    {"value": "chinese_cht", "label": "中文（繁体）"},
    {"value": "en", "label": "英语"},
    {"value": "japan", "label": "日语"},
    {"value": "korean", "label": "韩语"},
    {"value": "latin", "label": "拉丁语系"},
    {"value": "arabic", "label": "阿拉伯语"},
    {"value": "cyrillic", "label": "西里尔语系"},
    {"value": "devnagari", "label": "天城文"},
]


def _opt(key: str, label: str, kind: str, default: Any, help_text: str = "", **extra: Any) -> dict:
    item = {"key": key, "label": label, "type": kind, "default": default, "help": help_text}
    item.update(extra)
    return item


PAGE_RANGES_MINERU = _opt(
    "pageRanges", "页码范围", "text", "", "例如 1-10、2,4-6；留空解析全部页面。", placeholder="1-10"
)
PAGE_RANGE_AGENT = _opt(
    "pageRange", "页码范围", "text", "", "仅支持单页或连续范围，例如 5、1-10。", placeholder="1-10"
)
PADDLE_PAGE_RANGES = _opt(
    "pageRanges", "页码范围", "text", "", "例如 1-10 或 2,4-6；留空处理全部页面。", placeholder="1-10"
)
PADDLE_EXPORT_WORD = _opt(
    "exportWord", "生成 Word 文档", "boolean", False,
    "PaddleOCR 官方接口不直接返回 Word；开启后由本站根据识别结果生成 .docx。"
)

MINERU_HTML_OPTIONS = [
    _opt("extraFormats", "附加导出格式", "multi_select", [], "HTML 源文件仅输出 Markdown。", choices=[], modes=["upload", "url"]),
]

MINERU_PRECISE_COMMON_OPTIONS = [
    _opt("language", "文档语言", "select", "ch", "影响 OCR 与版面识别效果。", choices=COMMON_LANGUAGES),
    _opt("isOcr", "强制 OCR", "boolean", False, "扫描件或图片型 PDF 建议开启。"),
    _opt("enableFormula", "公式识别", "boolean", True, "识别行内与独立数学公式并保留 LaTeX。"),
    _opt("enableTable", "表格识别", "boolean", True, "识别表格结构并转换为 Markdown / HTML。"),
    _opt("extraFormats", "附加导出格式", "multi_select", [], "基础结果始终包含 Markdown 与 JSON。", choices=[
        {"value": "docx", "label": "Word DOCX"},
        {"value": "html", "label": "HTML"},
        {"value": "latex", "label": "LaTeX"},
    ]),
    PAGE_RANGES_MINERU,
    _opt("noCache", "忽略 URL 缓存", "boolean", False, "仅 URL 输入有效，重新抓取最新内容。", modes=["url"]),
]

MINERU_PRECISE_MODELS = [
    {
        "id": "vlm",
        "name": "MinerU VLM",
        "tag": "推荐",
        "description": "视觉语言模型驱动，复杂版面、公式、表格与扫描件表现更稳。",
        "option_profile": "precise",
        "extensions": ["pdf", "png", "jpg", "jpeg", "jp2", "webp", "gif", "bmp", "doc", "docx", "ppt", "pptx", "xls", "xlsx"],
        "options": MINERU_PRECISE_COMMON_OPTIONS,
    },
    {
        "id": "pipeline",
        "name": "MinerU Pipeline",
        "tag": "稳定",
        "description": "经典多阶段流水线，速度与稳定性均衡，适合批量文档。",
        "option_profile": "precise",
        "extensions": ["pdf", "png", "jpg", "jpeg", "jp2", "webp", "gif", "bmp", "doc", "docx", "ppt", "pptx", "xls", "xlsx"],
        "options": MINERU_PRECISE_COMMON_OPTIONS,
    },
    {
        "id": "MinerU-HTML",
        "name": "MinerU HTML",
        "tag": "网页正文",
        "description": "专用于 HTML 网页，抽取正文并生成 Markdown。",
        "option_profile": "html",
        "extensions": ["html", "htm"],
        "options": MINERU_HTML_OPTIONS,
    },
]

MINERU_AGENT_OPTIONS = [
    _opt("language", "文档语言", "select", "ch", "仅对 PDF 文件生效。", choices=COMMON_LANGUAGES),
    _opt("isOcr", "开启 OCR", "boolean", False, "仅对 PDF 文件生效。"),
    _opt("enableFormula", "公式识别", "boolean", True, "识别数学公式。"),
    _opt("enableTable", "表格识别", "boolean", True, "识别表格结构。"),
    PAGE_RANGE_AGENT,
]

PADDLE_DOC_EXTENSIONS = ["pdf", "png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp"]

PADDLE_STRUCTURE_OPTIONS = [
    _opt("useDocOrientationClassify", "文档方向分类", "boolean", False, "自动判断页面方向。"),
    _opt("useDocUnwarping", "文档扭曲矫正", "boolean", False, "对倾斜、弯曲的扫描件作几何校正。"),
    _opt("useTextlineOrientation", "文本行方向分类", "boolean", False, "处理旋转或倒置的文本行。"),
    _opt("useTableRecognition", "表格识别", "boolean", True, "恢复表格结构。"),
    _opt("useFormulaRecognition", "公式识别", "boolean", True, "识别公式并输出 LaTeX。"),
    _opt("useChartRecognition", "图表识别", "boolean", False, "解析统计图、流程图等图表。"),
    _opt("useSealRecognition", "印章识别", "boolean", False, "检测并识别印章区域。"),
    _opt("useRegionDetection", "区域检测", "boolean", False, "增加版面区域检测。"),
    _opt("prettifyMarkdown", "美化 Markdown", "boolean", True, "规整标题层级与段落排版。"),
    _opt("returnMarkdownImages", "返回 Markdown 图片", "boolean", True, "保留图片并从结果中返回。"),
    _opt("showFormulaNumber", "显示公式编号", "boolean", False, "保留公式编号。"),
    _opt("visualize", "生成可视化图", "boolean", True, "输出版面、表格等可视化图片。"),
    PADDLE_PAGE_RANGES,
    PADDLE_EXPORT_WORD,
]

def _paddle_vl_options() -> list[dict]:
    return [
        _opt("useDocOrientationClassify", "文档方向分类", "boolean", False, "自动判断页面方向。"),
        _opt("useDocUnwarping", "文档扭曲矫正", "boolean", False, "对弯折、倾斜页面作矫正。"),
        _opt("useLayoutDetection", "版面检测", "boolean", True, "先定位标题、段落、表格、图片等区域。"),
        _opt("useChartRecognition", "图表识别", "boolean", False, "解析图表内容。"),
        _opt("useSealRecognition", "印章识别", "boolean", False, "识别并保留印章。"),
        _opt("useOcrForImageBlock", "图片块 OCR", "boolean", False, "对图片块内的文字额外执行 OCR。"),
        _opt("prettifyMarkdown", "美化 Markdown", "boolean", True, "规整 Markdown 排版。"),
        _opt("returnMarkdownImages", "返回 Markdown 图片", "boolean", True, "保留图片资源。"),
        _opt("mergeTables", "跨页合并表格", "boolean", True, "尝试合并跨页表格。"),
        _opt("relevelTitles", "标题重分级", "boolean", True, "根据文档结构重新整理标题级别。"),
        _opt("restructurePages", "跨页结构还原", "boolean", True, "识别跨页段落与结构。"),
        _opt("temperature", "生成温度", "number", 0.0, "越低越稳定；VLM 生成参数。", min=0, max=2, step=0.1, advanced=True),
        _opt("topP", "Top P", "number", 0.95, "核采样阈值，范围 (0, 1]。", min=0.01, max=1, step=0.01, advanced=True),
        _opt("maxNewTokens", "最大生成 Token", "number", 4096, "单个区域的生成上限。", min=64, max=32768, step=64, advanced=True),
        _opt("visualize", "生成可视化图", "boolean", True, "输出版面与识别可视化结果。"),
        PADDLE_PAGE_RANGES,
        PADDLE_EXPORT_WORD,
    ]

PADDLE_OCR_OPTIONS = [
    _opt("useDocOrientationClassify", "文档方向分类", "boolean", False, "自动判断页面方向。"),
    _opt("useDocUnwarping", "文档扭曲矫正", "boolean", False, "对弯曲、倾斜页面作矫正。"),
    _opt("useTextlineOrientation", "文本行方向分类", "boolean", True, "处理旋转或倒置文本行。"),
    _opt("textDetLimitSideLen", "检测边长上限", "number", 960, "文字检测时缩放后的最长边。", min=320, max=4096, step=32, advanced=True),
    _opt("textDetBoxThresh", "检测框阈值", "number", 0.6, "取值范围 0–1。", min=0, max=1, step=0.05, advanced=True),
    _opt("textRecScoreThresh", "识别置信度阈值", "number", 0.0, "过滤低于阈值的文本结果。", min=0, max=1, step=0.05, advanced=True),
    _opt("visualize", "生成可视化图", "boolean", True, "输出 OCR 可视化图片。"),
    PADDLE_PAGE_RANGES,
]

PADDLE_DOC_MODELS = [
    {
        "id": "PP-StructureV3",
        "name": "PP-StructureV3",
        "tag": "结构化解析",
        "description": "版面分析 + 表格 / 公式 / 图表 / 印章识别，适合论文、财报与复杂版式。",
        "extensions": PADDLE_DOC_EXTENSIONS,
        "options": PADDLE_STRUCTURE_OPTIONS,
    },
    {
        "id": "PaddleOCR-VL-1.8",
        "name": "PaddleOCR-VL 1.8",
        "tag": "最新",
        "description": "新一代多模态文档解析模型，支持版面还原、跨页表格与公式。",
        "extensions": PADDLE_DOC_EXTENSIONS,
        "options": _paddle_vl_options(),
    },
    {
        "id": "PaddleOCR-VL-1.6",
        "name": "PaddleOCR-VL 1.6",
        "tag": "VLM",
        "description": "成熟的视觉语言文档解析版本，适合高精度 Markdown 转换。",
        "extensions": PADDLE_DOC_EXTENSIONS,
        "options": _paddle_vl_options(),
    },
    {
        "id": "PaddleOCR-VL-1.5",
        "name": "PaddleOCR-VL 1.5",
        "tag": "VLM",
        "description": "适用于复杂版面的视觉语言解析版本。",
        "extensions": PADDLE_DOC_EXTENSIONS,
        "options": _paddle_vl_options(),
    },
    {
        "id": "PaddleOCR-VL",
        "name": "PaddleOCR-VL",
        "tag": "经典",
        "description": "PaddleOCR-VL 初代模型，适合兼容旧流程。",
        "extensions": PADDLE_DOC_EXTENSIONS,
        "options": _paddle_vl_options(),
    },
]

PADDLE_OCR_MODELS = [
    {
        "id": "PP-OCRv6",
        "name": "PP-OCRv6",
        "tag": "推荐",
        "description": "最新通用 OCR，适合扫描件、票据、截图和图片文字提取。",
        "extensions": PADDLE_DOC_EXTENSIONS,
        "options": PADDLE_OCR_OPTIONS,
    },
    {
        "id": "PP-OCRv5",
        "name": "PP-OCRv5",
        "tag": "通用",
        "description": "稳定通用 OCR，适合常规图片与文档文字识别。",
        "extensions": PADDLE_DOC_EXTENSIONS,
        "options": PADDLE_OCR_OPTIONS,
    },
    {
        "id": "PP-OCRv5-latin",
        "name": "PP-OCRv5 Latin",
        "tag": "拉丁语系",
        "description": "针对拉丁字母语种优化的 OCR。",
        "extensions": PADDLE_DOC_EXTENSIONS,
        "options": PADDLE_OCR_OPTIONS,
    },
]

PROVIDER_CATALOG: dict[str, dict[str, Any]] = {
    "mineru": {
        "id": "mineru",
        "name": "MinerU",
        "eyebrow": "高精度文档理解",
        "description": "面向复杂 PDF、扫描件、Office 与网页的 Markdown / JSON 解析。",
        "accent": "#d65f43",
        "features": [
            {
                "id": "precise",
                "name": "精准解析",
                "tag": "完整能力",
                "description": "高精度版面、公式、表格与多模态内容抽取，支持单文件上传或 URL。",
                "requires_token": True,
                "input_modes": ["upload", "url"],
                "max_file_mb": 200,
                "max_pages": 200,
                "output_formats": ["md", "json", "zip", "docx", "html", "latex"],
                "models": MINERU_PRECISE_MODELS,
            },
            {
                "id": "agent",
                "name": "Agent 轻量解析",
                "tag": "免 Token · 快速",
                "description": "固定轻量流水线，适合 10 MB / 20 页以内的 PDF、图片和 Office 文档。",
                "requires_token": False,
                "input_modes": ["upload", "url"],
                "max_file_mb": 10,
                "max_pages": 20,
                "output_formats": ["md", "json", "zip"],
                "models": [
                    {
                        "id": "pipeline",
                        "name": "Agent Pipeline",
                        "tag": "固定引擎",
                        "description": "轻量 pipeline，仅输出 Markdown，适合快速提取。",
                        "extensions": ["pdf", "png", "jpg", "jpeg", "jp2", "webp", "gif", "bmp", "doc", "docx", "ppt", "pptx", "xls", "xlsx"],
                        "options": MINERU_AGENT_OPTIONS,
                    }
                ],
            },
        ],
    },
    "paddle": {
        "id": "paddle",
        "name": "PaddleOCR",
        "eyebrow": "多模型 OCR 与文档解析",
        "description": "从通用文字识别到 PP-StructureV3、PaddleOCR-VL 系列的一体化识别能力。",
        "accent": "#246faa",
        "features": [
            {
                "id": "document_parsing",
                "name": "文档解析",
                "tag": "版面 + Markdown",
                "description": "恢复阅读顺序、标题、表格、公式与图片，输出结构化 Markdown 和可视化结果。",
                "requires_token": True,
                "input_modes": ["upload", "url"],
                "max_file_mb": 200,
                "output_formats": ["md", "json", "zip"],
                "models": PADDLE_DOC_MODELS,
            },
            {
                "id": "ocr",
                "name": "文字识别 OCR",
                "tag": "纯文本提取",
                "description": "面向扫描件、截图、票据等内容的轻量 OCR，返回文字、置信度与可视化图。",
                "requires_token": True,
                "input_modes": ["upload", "url"],
                "max_file_mb": 200,
                "output_formats": ["md", "json", "txt", "zip"],
                "models": PADDLE_OCR_MODELS,
            },
        ],
    },
}


def all_model_keys() -> list[str]:
    keys: list[str] = []
    for provider, item in PROVIDER_CATALOG.items():
        for feature in item["features"]:
            for model in feature["models"]:
                keys.append(f"{provider}:{feature['id']}:{model['id']}")
    return keys


def get_provider(provider: str) -> dict[str, Any] | None:
    return PROVIDER_CATALOG.get(provider)


def get_feature(provider: str, feature_id: str) -> dict[str, Any] | None:
    provider_item = get_provider(provider)
    if not provider_item:
        return None
    return next((f for f in provider_item["features"] if f["id"] == feature_id), None)


def get_model(provider: str, feature_id: str, model_id: str) -> dict[str, Any] | None:
    feature = get_feature(provider, feature_id)
    if not feature:
        return None
    return next((m for m in feature["models"] if m["id"] == model_id), None)


def catalog_for_client() -> list[dict[str, Any]]:
    return [deepcopy(PROVIDER_CATALOG["mineru"]), deepcopy(PROVIDER_CATALOG["paddle"])]
