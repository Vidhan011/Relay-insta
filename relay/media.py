import io
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from .db import MEDIA, emit, one, stamp, uid
from .workflow import Rejected

SIZE=32*1024*1024
META_IMAGE_LIMIT=8*1024*1024
Image.MAX_IMAGE_PIXELS=24_000_000

def inspect(data):
    try:
        with __import__("warnings").catch_warnings():
            __import__("warnings").simplefilter("error",Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as im:
                kind=im.format
                width,height=im.size
                im.verify()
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

def transform(c,asset,aspect):
    sizes={"9:16":(1080,1920),"4:5":(1080,1350),"1:1":(1080,1080),"16:9":(1280,720)}
    if aspect not in sizes or not asset["media_type"].startswith("image/"):
        raise Rejected("Select a supported image and aspect ratio.",400)
    buffer=io.BytesIO()
    with Image.open(MEDIA/asset["file"]) as im:
        ImageOps.fit(ImageOps.exif_transpose(im).convert("RGB"),sizes[aspect],method=Image.Resampling.LANCZOS).save(buffer,"JPEG",quality=92)
    return insert_asset(c,buffer.getvalue(),asset["brand_id"],asset["name"]+" · "+aspect,asset["caption"],asset["disclosure"],asset["rights_until"],asset["id"],rights_basis=asset["rights_basis"],disclosure_mode=asset["disclosure_mode"])

def instagram_jpeg(asset):
    """Validate the stored asset is a publishable Instagram JPEG."""
    try:
        path=MEDIA/asset["file"]
        data=path.read_bytes()
        if len(data)>META_IMAGE_LIMIT:
            raise Rejected("Instagram images must be 8 MiB or smaller.")
        with Image.open(io.BytesIO(data)) as image:
            if image.format!="JPEG":
                raise Rejected("The stored image must be a JPEG for Instagram.")
            width,height=ImageOps.exif_transpose(image).size
            if not 0.8<=width/height<=1.91:
                raise Rejected("Crop the JPEG to an aspect ratio from 4:5 through 1.91:1.")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise Rejected("The stored JPEG could not be decoded. Export a new JPEG and approve it.") from None
    return data
