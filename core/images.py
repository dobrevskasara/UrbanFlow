"""Обработка на прикачени фотографии од пријави: проверка, ротација, смалување и бришење на метаподатоци."""

from io import BytesIO

from django import forms
from django.conf import settings
from django.core.files.base import ContentFile
from django.utils.translation import gettext as _
from PIL import Image, ImageOps

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}


def sanitize_report_photo(upload):
    """Проверува прикачена слика и враќа нова, чиста JPEG слика (ContentFile).

    * одбива големи фајлови, непознати формати и огромни димензии (decompression bomb)
    * ја применува EXIF ротацијата, па ги брише сите EXIF/GPS метаподатоци со повторно кодирање
    * ја смалува подолгата страна на REPORT_PHOTO_MAX_SIDE
    """
    max_bytes = settings.REPORT_PHOTO_MAX_BYTES
    if upload.size > max_bytes:
        raise forms.ValidationError(_("Сликата е премногу голема (најмногу %(mb)d MB).") % {"mb": max_bytes // (1024 * 1024)})

    try:
        upload.seek(0)
        img = Image.open(upload)
        if img.format not in ALLOWED_FORMATS:
            raise forms.ValidationError(_("Дозволени се JPG, PNG или WEBP."))
        if img.width * img.height > settings.REPORT_PHOTO_MAX_PIXELS:
            raise forms.ValidationError(_("Сликата има премногу голема резолуција."))
        img.load()
        img = ImageOps.exif_transpose(img)
    except forms.ValidationError:
        raise
    except Exception:  # оштетена слика, Image.DecompressionBombError, OSError...
        raise forms.ValidationError(_("Фајлот не е валидна слика."))

    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        background = Image.new("RGB", img.size, (255, 255, 255))
        background.paste(img, mask=img.getchannel("A"))
        img = background
    else:
        img = img.convert("RGB")

    side = settings.REPORT_PHOTO_MAX_SIDE
    img.thumbnail((side, side))

    out = BytesIO()
    img.save(out, format="JPEG", quality=85, optimize=True)
    return ContentFile(out.getvalue(), name="photo.jpg")
