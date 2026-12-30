import base64
import re
import warnings
from io import BytesIO

from flask import current_app
from PIL import Image, ImageOps, UnidentifiedImageError


ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_IMAGE_PIXELS = 25_000_000
PHOTO_SIZE = (512, 512)
MAX_STORED_DATA_URL_BYTES = 300 * 1024
DATA_URL_PREFIX = "data:image/jpeg;base64,"
MAX_STORED_IMAGE_BYTES = (
    (MAX_STORED_DATA_URL_BYTES - len(DATA_URL_PREFIX)) // 4
) * 3
DATA_URL_PATTERN = re.compile(
    r"data:image/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}"
)


class ProfilePhotoError(ValueError):
    """Kesalahan validasi foto profil."""


class UnsupportedProfilePhotoError(ProfilePhotoError):
    """Format foto tidak didukung."""


class ProfilePhotoTooLargeError(ProfilePhotoError):
    """Ukuran foto melampaui batas."""


class UnreadableProfilePhotoError(ProfilePhotoError):
    """Berkas foto tidak dapat dibaca."""


def stored_photo_url(user):
    if not user:
        return None
    value = user.get("profile_photo_url")
    if isinstance(value, str) and DATA_URL_PATTERN.fullmatch(value):
        return value
    return None


def _encode_jpeg(image, quality):
    output = BytesIO()
    image.save(output, format="JPEG", quality=quality, optimize=True)
    return output.getvalue()


def _normalized_jpeg(data_bytes):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data_bytes)) as image:
                if image.format not in ALLOWED_FORMATS:
                    raise UnsupportedProfilePhotoError
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise UnreadableProfilePhotoError
                image.verify()

            with Image.open(BytesIO(data_bytes)) as image:
                image = ImageOps.exif_transpose(image)
                image.load()
                image = image.convert("RGB")
                width, height = image.size
                side = min(width, height)
                left = (width - side) // 2
                top = (height - side) // 2
                image = image.crop((left, top, left + side, top + side))
                image = image.resize(PHOTO_SIZE, Image.Resampling.LANCZOS)
                image.info.clear()

                for size in (PHOTO_SIZE, (384, 384), (256, 256)):
                    if image.size != size:
                        image = image.resize(size, Image.Resampling.LANCZOS)
                    for quality in (85, 75, 65, 55, 45, 35):
                        jpeg_bytes = _encode_jpeg(image, quality)
                        if len(jpeg_bytes) <= MAX_STORED_IMAGE_BYTES:
                            return jpeg_bytes
        raise ProfilePhotoTooLargeError
    except (
        UnsupportedProfilePhotoError,
        ProfilePhotoTooLargeError,
        UnreadableProfilePhotoError,
    ):
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        UnidentifiedImageError,
        OSError,
        SyntaxError,
        ValueError,
    ) as error:
        raise UnreadableProfilePhotoError from error


def save_photo(data_bytes):
    max_bytes = current_app.config["PROFILE_PHOTO_MAX_BYTES"]
    if len(data_bytes) > max_bytes:
        raise ProfilePhotoTooLargeError

    jpeg_bytes = _normalized_jpeg(data_bytes)
    encoded_photo = base64.b64encode(jpeg_bytes).decode("ascii")
    return f"{DATA_URL_PREFIX}{encoded_photo}"
