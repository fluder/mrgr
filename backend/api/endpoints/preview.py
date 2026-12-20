import zlib
import httpx
from fastapi import APIRouter, Request, Response

router = APIRouter()

_PLANTUML_B64 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_"


def _encode(data: bytes) -> str:
    compressed = zlib.compress(data, 9)
    deflated = compressed[2:-4]  # strip 2-byte zlib header and 4-byte Adler-32 checksum
    out = []
    for i in range(0, len(deflated), 3):
        b1 = deflated[i]
        b2 = deflated[i + 1] if i + 1 < len(deflated) else 0
        b3 = deflated[i + 2] if i + 2 < len(deflated) else 0
        out.append(_PLANTUML_B64[b1 >> 2])
        out.append(_PLANTUML_B64[((b1 & 3) << 4) | (b2 >> 4)])
        out.append(_PLANTUML_B64[((b2 & 0xf) << 2) | (b3 >> 6)])
        out.append(_PLANTUML_B64[b3 & 0x3f])
    return "".join(out)


@router.post("/preview/puml", tags=["preview"])
async def preview_puml(request: Request):
    source = await request.body()
    encoded = _encode(source)
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"http://plantuml:8080/svg/{encoded}",
            timeout=15.0,
        )
    return Response(content=resp.content, media_type="image/svg+xml")
