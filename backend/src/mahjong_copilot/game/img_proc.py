"""Image processing and visual analysis for the Majsoul game screen."""

from __future__ import annotations

import io
from enum import Enum, auto
from typing import TYPE_CHECKING, Any, ClassVar

from PIL import Image, ImageChops, ImageStat

from ..logging_setup import LOGGER
from ..paths import template_path

if TYPE_CHECKING:  # pragma: no cover
    from .browser import GameBrowser


def img_avg_diff(base_img: Image.Image, input_img: Image.Image, mask_img: Image.Image | None = None) -> float:
    """Average per-channel difference between two images, optionally restricted to a mask.

    ``mask_img``: only pixels where the mask is non-black are compared. ``input_img`` is resized
    to the mask size, or to ``base_img`` size when no mask is given.
    """
    if mask_img is not None:
        size = mask_img.size
        base_img = base_img.resize(size, Image.Resampling.LANCZOS)
    else:
        size = base_img.size
    input_img = input_img.resize(size, Image.Resampling.LANCZOS)

    if mask_img is not None:
        mask_l = mask_img.convert("L")
        modified_mask = mask_l.point(lambda p: 255 if p != 0 else 0)
        white = Image.new("RGB", size, "white")
        base_img = Image.composite(base_img.convert("RGB"), white, modified_mask)
        input_img = Image.composite(input_img.convert("RGB"), white, modified_mask)
        diff = ImageChops.difference(base_img, input_img)
        stat = ImageStat.Stat(diff, mask=modified_mask)
        if modified_mask.getbbox() is None:
            return 0.0
    else:
        diff = ImageChops.difference(base_img.convert("RGB"), input_img.convert("RGB"))
        stat = ImageStat.Stat(diff)
    return sum(stat.mean) / len(stat.mean)


class ImgTemplate(Enum):
    """Game screen templates."""

    MAIN_MENU = auto()


class GameVisual:
    """Screenshot template matching."""

    #: Template file names per template
    TEMPLATE_FILES: ClassVar[dict[ImgTemplate, tuple[str, str]]] = {
        ImgTemplate.MAIN_MENU: ("mainmenu.png", "mainmenu_mask.png"),
    }

    def __init__(self, browser: GameBrowser) -> None:
        if browser is None:
            raise ValueError("Browser is None")
        self.browser = browser
        self.templates: dict[ImgTemplate, tuple[Image.Image, Image.Image]] = {}
        self._load_templates()

    def _load_templates(self) -> None:
        for template, (img_file, mask_file) in self.TEMPLATE_FILES.items():
            try:
                base = Image.open(template_path(img_file)).convert("RGB")
                mask = Image.open(template_path(mask_file)).convert("L")
                self.templates[template] = (base, mask)
            except Exception as exc:  # pragma: no cover - missing bundled resources
                LOGGER.error("Failed to load template %s: %s", img_file, exc, exc_info=True)

    @staticmethod
    def match_image(template: ImgTemplate, input_img: Image.Image, thres: float = 30.0) -> tuple[bool, float]:
        """Compare an in-memory image with a template (pure function, easy to test)."""
        visual = _TEMPLATE_CACHE.get(template)
        if visual is None:
            return False, -1.0
        base_img, mask = visual
        try:
            diff = img_avg_diff(base_img, input_img, mask)
            return diff < thres, diff
        except Exception as exc:
            LOGGER.error("Error in testing template %s: %s", template.name, exc, exc_info=True)
            return False, -1.0

    async def comp_temp(self, template: ImgTemplate, thres: float = 30.0) -> tuple[bool, float]:
        """Take a screenshot and compare it with ``template``."""
        img_bytes: bytes | None = await self.browser.screenshot()
        if img_bytes is None:
            return False, -1.0
        if template not in self.templates:
            return False, -1.0
        img_input = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        base_img, mask = self.templates[template]
        try:
            diff = img_avg_diff(base_img, img_input, mask)
            return diff < thres, diff
        except Exception as exc:
            LOGGER.error("Error in testing template %s: %s", template.name, exc, exc_info=True)
            return False, -1.0


class _TemplateCache:
    """Lazy cache for matching without a browser instance (used by :meth:`GameVisual.match_image`)."""

    def __init__(self) -> None:
        self._items: dict[ImgTemplate, tuple[Image.Image, Image.Image] | None] = {}

    def get(self, template: ImgTemplate) -> tuple[Image.Image, Image.Image] | None:
        if template not in self._items:
            try:
                img_file, mask_file = GameVisual.TEMPLATE_FILES[template]
                base = Image.open(template_path(img_file)).convert("RGB")
                mask = Image.open(template_path(mask_file)).convert("L")
                self._items[template] = (base, mask)
            except Exception:  # pragma: no cover
                self._items[template] = None
        return self._items[template]


_TEMPLATE_CACHE: Any = _TemplateCache()
