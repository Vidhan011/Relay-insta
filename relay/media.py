import hashlib
import hmac
import io
import ipaddress
import os
import re
import shutil
import subprocess
import json
import time
import warnings
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode, urlparse

import httpx

from PIL import Image, ImageOps, UnidentifiedImageError

from .db import MEDIA, emit, one, stamp, uid
from .workflow import Rejected

SIZE=32*1024*1024
META_IMAGE_LIMIT=8*1024*1024
MEDIA_TTL=900
REQUEST_KEY=re.compile(r"(?:job-[a-f0-9]{12}\.[1-9][0-9]*|check-[a-f0-9]{12})")
Image.MAX_IMAGE_PIXELS=24_000_000

def inspect(data):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error",Image.DecompressionBombWarning)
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

def signing_key():
    return os.getenv("META_MEDIA_SIGNING_KEY") or os.getenv("META_TOKEN_KEY")

def signature(asset,expires,request_key=""):
    value=f"{asset}:{expires}" + (f":{request_key}" if request_key else "")
    return hmac.new(signing_key().encode(),value.encode(),hashlib.sha256).hexdigest()

def https_base(value):
    url=value.rstrip("/")
    try:
        parsed=urlparse(url)
        name=parsed.hostname
        if parsed.scheme!="https" or not name or "." not in name or parsed.username or parsed.password or parsed.query or parsed.fragment:
            return None
        if name in ("localhost","localhost.localdomain") or name.endswith((".localhost",".local",".internal")):
            return None
        try:
            address=ipaddress.ip_address(name)
        except ValueError:
            return url
        return url if address.is_global else None
    except ValueError:
        return None

def public_base():
    pointer=os.getenv("META_MEDIA_TUNNEL_URL_FILE")
    if pointer:
        try:
            return https_base(Path(pointer).read_text().strip())
        except OSError:
            return None
    return https_base(os.getenv("META_PUBLIC_MEDIA_BASE",""))

def hosting_configured():
    return bool(os.getenv("META_MEDIA_S3_BUCKET") or (public_base() and signing_key()))

def signed_url(asset,request_key=""):
    base=public_base()
    if not base or not signing_key():
        if not base and os.getenv("META_MEDIA_TUNNEL_URL_FILE"):
            raise Rejected("The temporary media origin is reconnecting. Wait for media hosting to be ready before retrying.")
        raise Rejected("Configure a public HTTPS media origin and signing key, or configure private S3 media storage.")
    expires=int(time.time())+MEDIA_TTL
    params={"expires":expires,"sig":signature(asset,expires,request_key)}
    if request_key:
        params["request"]=request_key
    return f"{base}/meta-media/{asset}?{urlencode(params)}"

def valid_signature(asset,expires,sig,request_key=""):
    return (signing_key() and expires and sig and re.fullmatch(r"[0-9a-f]{64}",sig)
            and (not request_key or REQUEST_KEY.fullmatch(request_key))
            and expires.isascii() and expires.isdecimal() and len(expires)<13 and int(expires)>=time.time()
            and hmac.compare_digest(signature(asset,expires,request_key),sig))

def instagram_jpeg(asset):
    try:
        path=MEDIA/asset["file"]
        with path.open("rb") as source:
            data=source.read(META_IMAGE_LIMIT+1)
        if len(data)>META_IMAGE_LIMIT:
            raise Rejected("Instagram images must be 8 MiB or smaller.")
        with Image.open(io.BytesIO(data)) as image:
            if image.format!="JPEG":
                raise Rejected("The stored image must be a JPEG for Instagram.")
            image.load()
            width,height=ImageOps.exif_transpose(image).size
            if not 320<=width<=1440:
                raise Rejected("Export a JPEG between 320 and 1440 pixels wide.")
            if not 0.8<=width/height<=1.91:
                raise Rejected("Crop the JPEG to an aspect ratio from 4:5 through 1.91:1.")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise Rejected("The stored JPEG could not be decoded. Export a new JPEG and approve it.") from None
    return data

def instagram_reel(asset):
    path=MEDIA/asset["file"]
    program=shutil.which("ffprobe")
    if not program:
        raise Rejected("Install FFmpeg with ffprobe to deploy Reel publishing.")
    try:
        if not path.is_file() or not 0<path.stat().st_size<=SIZE:
            raise ValueError("unsupported file size")
        output=subprocess.run([program,"-v","error","-show_format","-show_streams","-of","json",str(path)],
                              check=True,capture_output=True,timeout=8)
        record=json.loads(output.stdout)
        fmt=record["format"]
        video=next(s for s in record["streams"] if s["codec_type"]=="video")
        audio=[s for s in record["streams"] if s["codec_type"]=="audio"]
        width,height=int(video["width"]),int(video["height"])
        numerator,denominator=map(int,video["avg_frame_rate"].split("/"))
        duration=float(fmt["duration"])
        rate=numerator/denominator
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,StopIteration,ZeroDivisionError,TypeError):
        raise Rejected("The MP4 could not be inspected. Export a valid Reel and try again.") from None
    if "mp4" not in fmt["format_name"].split(",") or video["codec_name"] not in ("h264","hevc"):
        raise Rejected("Export an MP4 with H.264 or HEVC video for Instagram.")
    if any(stream["codec_name"]!="aac" or int(stream.get("sample_rate","0"))>48000 for stream in audio):
        raise Rejected("Use AAC audio at 48 kHz or below for a Reel.")
    if not (3<=duration<=900 and 23<=rate<=60 and 0.55<=width/height<=0.58 and width<=1920):
        raise Rejected("Use a 9:16 Reel with 23–60 FPS, 3 seconds to 15 minutes, and width up to 1920 px.")
    return path.read_bytes()


def s3_media_url(data,mime="image/jpeg"):
    try:
        from botocore.config import Config
        from botocore.exceptions import BotoCoreError, ClientError
        from botocore.session import get_session
    except ImportError:
        raise Rejected("Install the optional S3 media dependencies in requirements-media.txt.") from None
    endpoint=os.getenv("META_MEDIA_S3_ENDPOINT")
    if endpoint and not https_base(endpoint):
        raise Rejected("The S3 media endpoint must be a public HTTPS endpoint.")
    bucket=os.environ["META_MEDIA_S3_BUCKET"]
    key="relay/instagram/"+hashlib.sha256(data).hexdigest()+(".mp4" if mime=="video/mp4" else ".jpg")
    try:
        with closing(get_session().create_client("s3",endpoint_url=endpoint,
             region_name=os.getenv("META_MEDIA_S3_REGION") or None,
             config=Config(signature_version="s3v4",connect_timeout=4,read_timeout=6,retries={"total_max_attempts":1},
                           s3={"addressing_style":"path"}))) as client:
            client.put_object(Bucket=bucket,Key=key,Body=data,ContentType=mime,CacheControl="private, no-store")
            return client.generate_presigned_url("get_object",Params={"Bucket":bucket,"Key":key},ExpiresIn=MEDIA_TTL)
    except (BotoCoreError,ClientError,ValueError):
        raise Rejected("S3 media upload failed. Check the bucket endpoint and the worker’s PutObject/GetObject permissions.") from None

def execution_media(asset,request_key):
    mime=asset["media_type"]
    data=instagram_reel(asset) if mime=="video/mp4" else instagram_jpeg(asset)
    url=(s3_media_url(data,mime) if mime=="video/mp4" else s3_media_url(data)) if os.getenv("META_MEDIA_S3_BUCKET") else signed_url(asset["id"],request_key)
    location=urlparse(url)
    # Signatures are bearer credentials. Record only the origin, path and expiry.
    details={"url":f"{location.scheme}://{location.netloc}{location.path}",
             "expires":stamp(MEDIA_TTL),"request_key":request_key,"bytes":len(data)}
    return url,data,details

def verify_public_media(url,expected,expected_mime):
    try:
        with httpx.stream("GET",url,timeout=8,follow_redirects=False,headers={"Accept":expected_mime}) as response:
            if response.status_code!=200:
                raise Rejected(f"Media hosting returned HTTP {response.status_code}. Check public HTTPS hosting and generate a fresh signed URL.")
            mime=response.headers.get("content-type","").split(";",1)[0].lower()
            if mime!=expected_mime:
                raise Rejected(f"The signed media URL did not return {expected_mime}. Check for a tunnel or sign-in page.")
            length=response.headers.get("content-length")
            if length is not None and length!=str(len(expected)):
                raise Rejected("The signed media response has the wrong Content-Length. Check the stored media and media gateway.")
            received=bytearray()
            for chunk in response.iter_bytes():
                received.extend(chunk)
                if len(received)>len(expected):
                    break
            if received!=expected:
                raise Rejected("The signed media response differs from the approved creative. Check storage or proxy configuration.")
            return {"status":response.status_code,"content_type":mime,"content_length":length,"redirects":0}
    except httpx.HTTPError:
        raise Rejected("The signed media host could not be reached over public HTTPS. Restore the media origin or configure private S3 storage.") from None


def verify_public_jpeg(url,expected):
    return verify_public_media(url,expected,"image/jpeg")
