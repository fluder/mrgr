import base64
import re
from urllib.parse import urljoin, urlparse

_COOKIE_DOMAIN_RE = re.compile(r";\s*domain=[^;]*", re.IGNORECASE)


def _rewrite_set_cookie(cookie: str) -> str:
    return _COOKIE_DOMAIN_RE.sub("", cookie)

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from app.services import LoginService
from deps import login_service_dep
from infra.connection_manager import ws_connection_manager

router = APIRouter()

EXCLUDE_HEADERS_REQ = frozenset([
    "connection", "host", "keep-alive", "proxy-authenticate",
    "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade",
])

EXCLUDE_HEADERS_RESP = frozenset([
    "connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade",
    "content-security-policy", "content-security-policy-report-only", "x-frame-options",
])

_SKIP_SCHEMES = ("http://", "https://", "//", "data:", "javascript:", "mailto:", "blob:", "#")

_HEAD_RE = re.compile(r"(<head\b[^>]*>)", re.IGNORECASE)

# Injected to relay console + network events from the iframe to the parent via postMessage.
_DEVTOOLS_SCRIPT = """\
<script>(function(){
function _s(v){if(v===undefined)return'undefined';if(v===null)return'null';if(typeof v==='string')return v;if(typeof v==='number'||typeof v==='boolean')return String(v);if(v instanceof Error)return v.stack||v.toString();if(typeof v==='function')return'[Function: '+(v.name||'anon')+']';try{return JSON.stringify(v,function(k,x){if(typeof x==='function')return'[Function]';return x;},2);}catch(e){return String(v);}}
function _send(m){try{window.parent.postMessage(m,'*');}catch(e){}}
try{['log','info','warn','error','debug'].forEach(function(lvl){var o=console[lvl].bind(console);console[lvl]=function(){o.apply(console,arguments);_send({type:'mrgr_console',level:lvl,args:Array.from(arguments).map(_s),ts:Date.now()});};});}catch(e){_send({type:'mrgr_console',level:'error',args:['[mrgr] console patch failed: '+e],ts:Date.now()});}
window.addEventListener('error',function(e){_send({type:'mrgr_console',level:'error',args:[e.message+(e.filename?' ('+e.filename.split('/').pop()+':'+e.lineno+')':'')],ts:Date.now()});});
window.addEventListener('unhandledrejection',function(e){_send({type:'mrgr_console',level:'error',args:['Unhandled rejection: '+_s(e.reason)],ts:Date.now()});});
try{function _sendRes(e){var st=e.responseStatus>0?e.responseStatus:undefined;_send({type:'mrgr_net',event:'resource',id:Math.random().toString(36).slice(2),url:e.name,initiator:e.initiatorType||'other',status:st,dur:Math.round(e.duration),ts:Math.round((performance.timeOrigin||Date.now())+e.startTime)});}new PerformanceObserver(function(l){l.getEntries().forEach(_sendRes);}).observe({entryTypes:['resource'],buffered:true});var _nav=(performance.getEntriesByType('navigation')||[])[0];_send({type:'mrgr_net',event:'resource',id:Math.random().toString(36).slice(2),url:location.href,initiator:'navigate',status:_nav&&_nav.responseStatus>0?_nav.responseStatus:undefined,dur:_nav?Math.round(_nav.duration):0,ts:Math.round(performance.timeOrigin||Date.now())});}catch(e){_send({type:'mrgr_console',level:'debug',args:['[mrgr] perf: '+e],ts:Date.now()});}
})();</script>"""

# Listens for control commands (back, reload, click) sent via postMessage from the parent frame.
_CMD_SCRIPT = """\
<script>window.addEventListener('message',function(e){if(!e.data||typeof e.data!=='object')return;if(e.data.type==='mrgr_back')history.back();else if(e.data.type==='mrgr_reload')location.reload();else if(e.data.type==='mrgr_click'){var t=document.elementFromPoint(e.data.x,e.data.y);if(t)t.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,clientX:e.data.x,clientY:e.data.y,view:window}));}else if(e.data.type==='mrgr_get_cursor'){var t=document.elementFromPoint(e.data.x,e.data.y);window.parent.postMessage({type:'mrgr_cursor',cursor:t?window.getComputedStyle(t).cursor:'default'},'*');}});</script>"""

# Injected into every proxied HTML page to keep history API navigation within the proxy.
_NAV_INTERCEPT_TEMPLATE = """\
<script>(function(){{
var B="{proxy_base}",O="{origin}";
function _dbg(lv,msg){{try{{window.parent.postMessage({{type:'mrgr_console',level:lv,args:[msg],ts:Date.now()}},'*')}}catch(e){{}}}}
function r(u){{
  if(!u)return u;u=String(u);
  if(u.startsWith(B))return u;
  if(u.startsWith("//"))return u;
  if(u.startsWith(O))return B+u.slice(O.length)||"/";
  if(/^https?:\\/\\//.test(u))return u;
  if(u.startsWith("/"))return B+u;
  try{{var p=new URL(u,location.href);return B+p.pathname+p.search+p.hash;}}catch(e){{return u;}}
}}
var h=history,ps=h.pushState.bind(h),rs=h.replaceState.bind(h);
h.pushState=function(s,t,u){{return ps(s,t,u!=null?r(u):u);}};
h.replaceState=function(s,t,u){{return rs(s,t,u!=null?r(u):u);}};
var al=location.assign.bind(location),rp=location.replace.bind(location);
location.assign=function(u){{return al(r(u));}};
location.replace=function(u){{return rp(r(u));}};
var _ES=window.EventSource;
if(typeof _ES!=='undefined'){{
  window.EventSource=function(url,init){{
    var ou=String(url),ru=r(ou);
    _dbg('debug','[proxy] EventSource '+(ou!==ru?ou+' -> '+ru:ru));
    var es=new _ES(ru,init);
    es.addEventListener('open',function(){{_dbg('log','[proxy] EventSource open: '+ru);}},{{once:true}});
    es.addEventListener('error',function(){{
      var states=['CONNECTING','OPEN','CLOSED'],rs=states[es.readyState]||es.readyState;
      _dbg('error','[proxy] EventSource error ('+rs+'): '+ru);
      if(es.readyState===2&&typeof _F==='function'){{
        _F(ru,{{method:'HEAD'}}).then(function(res){{_dbg('error','[proxy]   endpoint HTTP '+res.status+(res.ok?'':' — check auth/CORS'));}}).catch(function(e){{_dbg('error','[proxy]   endpoint unreachable: '+e.message);}});
      }}
    }});
    return es;
  }};
  window.EventSource.prototype=_ES.prototype;
  Object.setPrototypeOf(window.EventSource,_ES);
}}
var _F=window.fetch;
if(typeof _F==='function'){{
  window.fetch=function(input,init){{
    if(typeof input==='string')return _F.call(this,r(input),init);
    if(input instanceof Request){{var ru=r(input.url);if(ru!==input.url)return _F.call(this,new Request(ru,input),init);}}
    return _F.call(this,input,init);
  }};
}}
var _XO=XMLHttpRequest.prototype.open;
XMLHttpRequest.prototype.open=function(m,u){{
  var a=Array.prototype.slice.call(arguments);a[1]=r(String(u));
  return _XO.apply(this,a);
}};
}})();</script>"""

_ATTR_RE = re.compile(
    r'(?P<attr>(?:src|href|action|data-src|data-href)\s*=\s*)(?P<q>["\'])(?P<url>[^"\']*?)(?P=q)',
    re.IGNORECASE,
)
_CSS_URL_RE = re.compile(
    r'url\((?P<q>["\']?)(?P<url>[^"\')\s]+?)(?P=q)\)',
    re.IGNORECASE,
)
_SRCSET_RE = re.compile(
    r'(?P<attr>srcset\s*=\s*)(?P<q>["\'])(?P<val>[^"\']*?)(?P=q)',
    re.IGNORECASE,
)


def _rewrite_url(url: str, proxy_base: str, base_url: str, origin: str) -> str:
    url = url.strip()
    if not url or url.startswith(("data:", "javascript:", "mailto:", "blob:", "#", "//")):
        return url
    # Absolute same-host URL — strip origin and route through proxy
    if url.startswith(origin):
        path_part = url[len(origin):]
        return proxy_base + (path_part or "/")
    # Other absolute URLs — leave untouched
    if url.startswith(("http://", "https://")):
        return url
    if url.startswith("/"):
        return proxy_base + url
    # Relative URL: resolve against base_url to get absolute path, then prepend proxy_base
    absolute = urljoin(base_url, url)
    p = urlparse(absolute)
    result = p.path
    if p.query:
        result += "?" + p.query
    if p.fragment:
        result += "#" + p.fragment
    return proxy_base + result


def _rewrite_srcset(srcset: str, proxy_base: str, base_url: str, origin: str) -> str:
    parts = [p.strip() for p in srcset.split(",") if p.strip()]
    rewritten = []
    for part in parts:
        tokens = part.split(None, 1)
        tokens[0] = _rewrite_url(tokens[0], proxy_base, base_url, origin)
        rewritten.append(" ".join(tokens))
    return ", ".join(rewritten)


def rewrite_html_urls(html: bytes, target_url: str, proxy_base: str) -> bytes:
    parsed = urlparse(target_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    text = html.decode("utf-8", errors="replace")

    def replace_attr(m: re.Match) -> str:
        return m.group("attr") + m.group("q") + _rewrite_url(m.group("url"), proxy_base, target_url, origin) + m.group("q")

    def replace_css(m: re.Match) -> str:
        return "url(" + m.group("q") + _rewrite_url(m.group("url"), proxy_base, target_url, origin) + m.group("q") + ")"

    def replace_srcset(m: re.Match) -> str:
        return m.group("attr") + m.group("q") + _rewrite_srcset(m.group("val"), proxy_base, target_url, origin) + m.group("q")

    text = _SRCSET_RE.sub(replace_srcset, text)
    text = _ATTR_RE.sub(replace_attr, text)
    text = _CSS_URL_RE.sub(replace_css, text)

    combined = _DEVTOOLS_SCRIPT + _CMD_SCRIPT + _NAV_INTERCEPT_TEMPLATE.format(proxy_base=proxy_base, origin=origin)
    text, n = _HEAD_RE.subn(lambda m: m.group(0) + combined, text, count=1)
    if not n:
        text = combined + text

    return text.encode("utf-8")


@router.api_route(
    "/proxy/{token}/{url:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
)
async def proxy_endpoint(
    token: str,
    url: str,
    request: Request,
    login: LoginService = Depends(login_service_dep),
):
    account = await login.authenticate(token)
    if not account:
        raise HTTPException(status_code=401, detail="Invalid token")

    agent = ws_connection_manager.get_agent(account.id)
    if agent is None:
        raise HTTPException(status_code=503, detail="Agent not connected")

    if not url.startswith(("http://", "https://")):
        url = f"http://{url}"

    req_headers = {k: v for k, v in request.headers.items() if k.lower() not in EXCLUDE_HEADERS_REQ}
    body_bytes = await request.body()
    body_b64 = base64.b64encode(body_bytes).decode("ascii") if body_bytes else None

    payload = {
        "type": "proxy_request",
        "method": request.method,
        "url": url,
        "headers": req_headers,
        "cookies": dict(request.cookies),
        "body": body_b64,
    }

    stream = agent.stream_request(payload)

    try:
        meta = await anext(stream)
    except StopAsyncIteration:
        return Response(status_code=502, content=b"Agent returned no response")
    except RuntimeError as exc:
        return Response(status_code=502, content=str(exc).encode())

    status_code = meta.get("status", 200)
    resp_headers = {
        k: v
        for k, v in meta.get("headers", {}).items()
        if k.lower() not in EXCLUDE_HEADERS_RESP
    }
    set_cookies = [_rewrite_set_cookie(c) for c in meta.get("set_cookies", [])]

    parsed_target = urlparse(url)
    origin = f"{parsed_target.scheme}://{parsed_target.netloc}"
    proxy_base = f"/api/proxy/{token}/{parsed_target.netloc}"

    if "location" in resp_headers:
        resp_headers["location"] = _rewrite_url(resp_headers["location"], proxy_base, url, origin)

    content_type = resp_headers.get("content-type", "")
    is_html = "text/html" in content_type or "application/xhtml" in content_type

    if is_html:
        chunks = []
        async for chunk in stream:
            if "body" in chunk:
                chunks.append(base64.b64decode(chunk["body"]))
        body = rewrite_html_urls(b"".join(chunks), url, proxy_base)
        resp_headers.pop("content-length", None)
        resp = Response(content=body, status_code=status_code, headers=resp_headers)
        for cookie in set_cookies:
            resp.raw_headers.append((b"set-cookie", cookie.encode("latin-1")))
        return resp

    async def body_iter():
        async for chunk in stream:
            if "body" in chunk:
                yield base64.b64decode(chunk["body"])

    resp = StreamingResponse(body_iter(), status_code=status_code, headers=resp_headers)
    for cookie in set_cookies:
        resp.raw_headers.append((b"set-cookie", cookie.encode("latin-1")))
    return resp
