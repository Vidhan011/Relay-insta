import io
from collections import Counter
from statistics import median_low

from PIL import Image, ImageOps, UnidentifiedImageError

from .db import MEDIA, emit, one, stamp, uid
from .workflow import Rejected

SIZE=32*1024*1024
Image.MAX_IMAGE_PIXELS=24_000_000

def inspect(data):
    try:
        with __import__("warnings").catch_warnings():
            __import__("warnings").simplefilter("error",Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as im:
                kind=im.format
                width,height=im.size
                im.verify()
            if kind in ("JPEG", "PNG", "WEBP"):
                with Image.open(io.BytesIO(data)) as source:
                    if source.getexif().get(274) in (5, 6, 7, 8):
                        width, height = height, width
        if kind in ("JPEG","PNG","WEBP"):
            ext,mime={"JPEG":(".jpg","image/jpeg"),"PNG":(".png","image/png"),"WEBP":(".webp","image/webp")}[kind]
            return ext,mime,width,height
    except (Image.DecompressionBombWarning,Image.DecompressionBombError,UnidentifiedImageError,OSError,SyntaxError,ValueError):
        pass
    if data[:5]==b"%PDF-" and b"%%EOF" in data[-1024:]:
        return ".pdf","application/pdf",None,None
    if data[4:8]==b"ftyp" and b"moov" in data and b"mdat" in data:
        return ".mp4","video/mp4",None,None
    raise Rejected("Upload a valid JPEG, PNG, WebP, PDF or MP4 file.",400)

def insert_asset(c,data,brand,name,caption,disclosure,rights,parent=None,*,rights_basis="unspecified",disclosure_mode="required"):
    if len(data)>SIZE:
        raise Rejected("Maximum upload size is 32 MB.",413)
    ext,mime,width,height=inspect(data)
    aid=uid("asset")
    file=aid+ext
    (MEDIA/file).write_bytes(data)
    c.execute("""INSERT INTO assets(id,brand_id,name,media_type,file,status,caption,disclosure,rights_until,version_of,width,height,created,
                                    rights_basis,disclosure_mode) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (aid,brand,name,mime,file,"Draft",caption,disclosure,rights,parent,width,height,stamp(),rights_basis,disclosure_mode))
    emit(c,"asset",f"Creative added · {name}")
    return one(c,"SELECT * FROM assets WHERE id=?",(aid,))

SIZES = {"9:16": (1080, 1920), "4:5": (1080, 1350), "1:1": (1080, 1080),
         "16:9": (1280, 720), "wide": (1080, 566)}


def feed_aspect(width, height):
    if width * 5 < height * 4:
        return "4:5"
    if width * 100 > height * 191:
        return "wide"
    return None


def edge_color(image):
    """Choose a representative colour from the most common opaque border tones."""
    w, h = image.size
    points = set()
    for i in range(128):
        x, y = (w - 1) * i // 127, (h - 1) * i // 127
        points.update(((x, 0), (x, h-1), (0, y), (w-1, y)))
    pixels = [image.getpixel(p) for p in sorted(points)]
    colors = [p[:3] for p in pixels if len(p) == 3 or p[3] >= 224]
    if len(colors) < len(pixels) / 2:
        return (255, 255, 255)

    def bucket(color):
        return tuple(channel // 24 for channel in color)

    dominant, _ = Counter(map(bucket, colors)).most_common(1)[0]
    group = [color for color in colors if bucket(color) == dominant]
    return tuple(median_low(channel) for channel in zip(*group))


def fit_jpeg(source, size):
    """Scale uniformly, centring the entire design on a solid matching canvas."""
    with Image.open(source) as original:
        if getattr(original, "is_animated", False):
            raise Rejected("Choose a still image for automatic fitting.", 400)
        image = ImageOps.exif_transpose(original)
        if image.mode not in ("RGB", "RGBA") or "transparency" in image.info:
            image = image.convert("RGBA" if image.has_transparency_data else "RGB")
        if size is None:
            size = SIZES.get(feed_aspect(*image.size), image.size)
        width, height = size
        scale = min(width / image.width, height / image.height)
        fitted = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        canvas = Image.new("RGB", size, edge_color(image))
        image = image.resize(fitted, Image.Resampling.LANCZOS)
        offset = ((width - image.width) // 2, (height - image.height) // 2)
        canvas.paste(image, offset, image if image.mode == "RGBA" else None)
        buffer = io.BytesIO()
        canvas.save(buffer, "JPEG", quality=95, subsampling=0)
        return buffer.getvalue()


def upload_asset(c, *args, **kwargs):
    original = insert_asset(c, *args, **kwargs)
    if not original["media_type"].startswith("image/"):
        return original
    if original["media_type"] == "image/jpeg" and not feed_aspect(original["width"], original["height"]):
        return original
    try:
        return transform(c, original, "auto")
    except Exception:
        (MEDIA / original["file"]).unlink(missing_ok=True)
        raise


def transform(c, asset, aspect):
    if not asset["media_type"].startswith("image/") or (aspect != "auto" and aspect not in SIZES):
        raise Rejected("Select a supported image and aspect ratio.", 400)
    source = MEDIA / asset["file"]
    try:
        label = "Auto-fit" if aspect == "auto" else aspect
        data = fit_jpeg(source, SIZES.get(aspect))
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise Rejected("Unable to fit this image. Check the original file.", 400) from exc
    version = insert_asset(c, data, asset["brand_id"], asset["name"][:100]+" · "+label,
                           asset["caption"], asset["disclosure"], asset["rights_until"], asset["id"],
                           rights_basis=asset["rights_basis"], disclosure_mode=asset["disclosure_mode"])
    c.execute("UPDATE assets SET alt_text=?,ai_generated=? WHERE id=?",
              (asset["alt_text"], asset["ai_generated"], version["id"]))
    return one(c, "SELECT * FROM assets WHERE id=?", (version["id"],))
