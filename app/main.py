import os
import time
from typing import Optional
from datetime import datetime, timedelta
from fastapi import FastAPI, HTTPException, Depends, Header, BackgroundTasks, Query
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from contextlib import asynccontextmanager

from app.services.scraper_service import MovieScraperService
from app.core.config import config

# Configuration
APP_NAME = config.APP_NAME
APP_ENV = config.APP_ENV
API_KEY = config.API_KEY

# Startup time
START_TIME = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global START_TIME
    START_TIME = time.time()
    print(f"🚀 {APP_NAME} starting in {APP_ENV} mode...")
    
    try:
        # Use async context manager only for active URL check
        async with MovieScraperService() as service:
            print(f"✅ Active URL: {service.get_active_url()}")
    except Exception as e:
        print(f"⚠️ Failed to detect active URL: {e}")
    
    yield
    print(f"👋 {APP_NAME} shutting down...")


app = FastAPI(
    title=APP_NAME,
    description="REST API wrapper for Movie Downloader",
    version="2.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =============================================================================
#                           CACHE
# =============================================================================
_cache: dict = {}
_cache_ttl: dict = {}
CACHE_TTL_SECONDS = config.CACHE_TTL

def get_cached(key: str):
    if key in _cache and datetime.now() < _cache_ttl.get(key, datetime.min):
        return _cache[key]
    return None

def set_cache(key: str, value: any, ttl_seconds: int = None):
    if ttl_seconds is None: ttl_seconds = CACHE_TTL_SECONDS
    _cache[key] = value
    _cache_ttl[key] = datetime.now() + timedelta(seconds=ttl_seconds)


# =============================================================================
#                           AUTH
# =============================================================================
async def verify_api_key(x_api_key: Optional[str] = Header(None)):
    if not API_KEY: return True
    if not x_api_key: raise HTTPException(401, "Missing API Key")
    if x_api_key != API_KEY: raise HTTPException(403, "Invalid API Key")
    return True


# =============================================================================
#                           MODELS
# =============================================================================
class VideoUrlRequest(BaseModel):
    url: str = Field(..., description="Movie URL")

class StreamRequest(BaseModel):
    url: str
    quality_id: Optional[str] = None

class DownloadRequest(BaseModel):
    url: str
    quality_id: Optional[str] = None
    embed_subtitle: bool = True

class HealthResponse(BaseModel):
    status: str
    timestamp: str

class StatusResponse(BaseModel):
    app_name: str
    environment: str
    uptime_seconds: float
    active_url: str
    version: str

class MovieItem(BaseModel):
    url: str
    title: str
    year: str
    type: str
    poster: str

class FeaturedResponse(BaseModel):
    status: bool
    count: int
    movies: list[MovieItem]

class VideoInfoResponse(BaseModel):
    status: bool
    video_id: Optional[str] = None
    video_name: Optional[str] = None
    poster: Optional[str] = None
    message: Optional[str] = None

class QualityOption(BaseModel):
    id: str
    resolution: str
    bandwidth: int

class StreamResponse(BaseModel):
    status: bool
    m3u8_url: Optional[str] = None
    qualities: Optional[list[QualityOption]] = None
    has_multiple_qualities: bool = False
    subtitle_url: Optional[str] = None
    message: Optional[str] = None

class DownloadResponse(BaseModel):
    status: bool
    file_path: Optional[str] = None
    file_name: Optional[str] = None
    message: Optional[str] = None

class SearchItem(BaseModel):
    url: str
    title: str
    year: str
    type: str
    poster: str
    rating: Optional[str] = None

class SearchResponse(BaseModel):
    status: bool
    query: str
    page: int
    count: int
    results: list[SearchItem]
    has_next_page: bool

class LatestItem(BaseModel):
    url: str
    title: str
    year: str
    type: str
    poster: str
    quality: Optional[str] = None

class LatestResponse(BaseModel):
    status: bool
    content_type: str
    page: int
    count: int
    items: list[LatestItem]
    has_next_page: bool


# =============================================================================
#                           ENDPOINTS
# =============================================================================

@app.get("/", tags=["Health"])
async def root():
    return {
        "message": "Movie Downloader API",
        "version": "2.0.0",
        "docs": "/docs",
        "health": "/health"
    }

@app.get("/health", response_model=HealthResponse, tags=["Health"])
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}

@app.get("/status", response_model=StatusResponse, tags=["Health"])
async def get_status(_: bool = Depends(verify_api_key)):
    try:
        active_url = MovieScraperService.BASE_WEB_URL or "unknown"
    except Exception:
        active_url = "unknown"
    
    uptime = time.time() - START_TIME if START_TIME else 0
    return {
        "app_name": APP_NAME,
        "environment": APP_ENV,
        "uptime_seconds": round(uptime, 2),
        "active_url": active_url,
        "version": "2.0.0"
    }

@app.get("/v1/featured", response_model=FeaturedResponse, tags=["Movies"])
async def get_featured(_: bool = Depends(verify_api_key)):
    try:
        if cached := get_cached("featured"): return cached
        
        async with MovieScraperService() as service:
            result = await service.get_featured_movies()
        
        if not result.get("status"):
            raise HTTPException(500, result.get("message"))
        
        response = {
            "status": True,
            "count": len(result.get("featured_movie", [])),
            "movies": result.get("featured_movie", [])
        }
        set_cache("featured", response)
        return response
    except HTTPException: raise
    except Exception as e: raise HTTPException(500, str(e))

@app.get("/v1/search", response_model=SearchResponse, tags=["Movies"])
async def search_content(
    q: str = Query(..., min_length=2),
    page: int = Query(1, ge=1),
    _: bool = Depends(verify_api_key)
):
    try:
        async with MovieScraperService() as service:
            result = await service.search_content(q, page)
        if not result.get("status"): raise HTTPException(400, result.get("message"))
        
        return {
            "status": True,
            "query": result.get("query"),
            "page": result.get("page"),
            "count": result.get("count"),
            "results": result.get("results"),
            "has_next_page": result.get("has_next_page")
        }
    except HTTPException: raise
    except Exception as e: raise HTTPException(500, str(e))

@app.get("/v1/latest", response_model=LatestResponse, tags=["Movies"])
async def get_latest(
    type: str = Query("all"),
    page: int = Query(1, ge=1),
    _: bool = Depends(verify_api_key)
):
    try:
        cache_key = f"latest_{type}_{page}"
        if page == 1 and (cached := get_cached(cache_key)): return cached
        
        async with MovieScraperService() as service:
            result = await service.get_latest_content(type, page)
        if not result.get("status"): raise HTTPException(500, result.get("message"))
        
        response = {
            "status": True,
            "content_type": result.get("content_type"),
            "page": result.get("page"),
            "count": result.get("count"),
            "items": result.get("items"),
            "has_next_page": result.get("has_next_page")
        }
        if page == 1: set_cache(cache_key, response)
        return response
    except HTTPException: raise
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/v1/video-info", response_model=VideoInfoResponse, tags=["Movies"])
async def get_video_info(req: VideoUrlRequest, _: bool = Depends(verify_api_key)):
    try:
        async with MovieScraperService() as service:
            result = await service.get_video_info(req.url)
        if not result.get("status"): return JSONResponse(400, result)
        return result
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/v1/get-stream", response_model=StreamResponse, tags=["Streaming"])
async def get_stream(req: StreamRequest, _: bool = Depends(verify_api_key)):
    try:
        async with MovieScraperService() as service:
            vid_info = await service.get_video_info(req.url)
            if not vid_info.get("status"): return JSONResponse(400, vid_info)
            
            embed = await service.get_embed_url()
            if not embed.get("status"): return JSONResponse(400, embed)
            
            m3u8_res = await service.get_m3u8_url()
            if not m3u8_res.get("status"): return JSONResponse(400, m3u8_res)
            
            subtitle = await service.get_subtitle_url()
            
            qualities = []
            for v in m3u8_res.get("variant_playlist", []):
                qualities.append({
                    "id": v.get("id"),
                    "resolution": v.get("resolution"),
                    "bandwidth": v.get("bandwidth")
                })
                
            final_url = m3u8_res.get("m3u8_url")
            if req.quality_id and m3u8_res.get("variant_playlist"):
                for v in m3u8_res.get("variant_playlist"):
                    if v.get("id") == req.quality_id:
                        service.set_m3u8_url(v.get("uri"))
                        final_url = service.get_current_m3u8_url()
                        break
            
            return {
                "status": True,
                "m3u8_url": final_url,
                "qualities": qualities,
                "has_multiple_qualities": len(qualities) > 1,
                "subtitle_url": subtitle.get("subtitle") if subtitle.get("status") else None
            }
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/v1/download", response_model=DownloadResponse, tags=["Download"])
async def download_video(req: DownloadRequest, _: bool = Depends(verify_api_key)):
    try:
        # Note: download_video can be long running.
        # We process it asynchronously here, but keep in mind HTTP timeout issues for clients.
        async with MovieScraperService() as service:
            # Flow: Info -> Embed -> M3U8 -> Download
            if not (await service.get_video_info(req.url)).get("status"): 
                return JSONResponse(400, {"status": False, "message": "Video info failed"})
            
            if not (await service.get_embed_url()).get("status"): 
                return JSONResponse(400, {"status": False, "message": "Embed URL failed"})
            
            m3u8_res = await service.get_m3u8_url()
            if not m3u8_res.get("status"): 
                return JSONResponse(400, {"status": False, "message": "M3U8 failed"})
            
            if req.quality_id:
                for v in m3u8_res.get("variant_playlist", []):
                    if v.get("id") == req.quality_id:
                        service.set_m3u8_url(v.get("uri"))
                        break
            
            dl_res = await service.download_video(req.embed_subtitle)
            if not dl_res.get("status"): return JSONResponse(500, dl_res)
            
            return {
                "status": True,
                "file_path": dl_res.get("path"),
                "file_name": os.path.basename(dl_res.get("path")),
                "message": "Download success"
            }
    except Exception as e: raise HTTPException(500, str(e))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=int(config.PORT), reload=APP_ENV == "development")
