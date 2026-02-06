import os
import re
import json
import random
import shutil
import asyncio
import subprocess
import m3u8
import m3u8_To_MP4
import requests # Still needed for some synchronous fallbacks
from loguru import logger
from bs4 import BeautifulSoup
from urllib.parse import unquote, urlparse
from vtt_to_srt.vtt_to_srt import ConvertFile
from curl_cffi import requests as cffi_requests
from curl_cffi.requests import AsyncSession

from app.core.config import config
from app.utils.crypto_utils import CryptoUtils, decode_passphrase


class MovieScraperService:
    """
    Service for scraping and downloading content from movie streaming sites.
    """
    
    MAIN_DOMAIN = "https://idlixian.com/"
    BASE_WEB_URL = None
    
    @classmethod
    async def detect_active_url(cls) -> str:
        """Auto-detect active URL by following redirect from main domain"""
        try:
            logger.info(f"Detecting active URL from {cls.MAIN_DOMAIN}...")
            async with AsyncSession(impersonate="chrome") as session:
                response = await session.get(
                    cls.MAIN_DOMAIN,
                    headers={"User-Agent": config.BASE_HEADERS["User-Agent"]},
                    allow_redirects=True,
                    timeout=15
                )
                final_url = response.url
                parsed = urlparse(final_url)
                base_url = f"{parsed.scheme}://{parsed.netloc}/"
                logger.success(f"Active URL detected: {base_url}")
                return base_url
        except Exception as e:
            logger.warning(f"Failed to auto-detect URL: {e}")
            return "https://tv12.idlixku.com/"
    
    def __init__(self):
        """Initialize the scraper service"""
        self._poster = None
        self._m3u8_url = None
        self._video_id = None
        self._embed_url = None
        self._video_name = None
        self._is_subtitle = None
        self._variant_playlist = None
        self._session: AsyncSession = None
        
        # Check FFMPEG availability
        self._check_ffmpeg()

    async def init_session(self):
        """Initialize the async session"""
        # Auto-detect active URL if not set
        if MovieScraperService.BASE_WEB_URL is None:
            MovieScraperService.BASE_WEB_URL = await self.detect_active_url()
        
        # Update headers with detected host
        parsed_url = urlparse(MovieScraperService.BASE_WEB_URL)
        config.BASE_HEADERS["Host"] = parsed_url.netloc
        config.BASE_HEADERS["Referer"] = MovieScraperService.BASE_WEB_URL
        
        self._session = AsyncSession(
            impersonate=random.choice(["chrome124", "chrome119", "chrome104"]),
            headers=config.BASE_HEADERS,
            debug=False,
        )

    async def close(self):
        """Close the async session"""
        if self._session:
            await self._session.close()

    async def __aenter__(self):
        await self.init_session()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()
    
    def _check_ffmpeg(self) -> None:
        """Check if FFMPEG is available in PATH"""
        if shutil.which('ffmpeg') is None:
            logger.warning("FFMPEG not found in PATH. Subtitle embedding will be disabled.")
    
    def get_active_url(self) -> str:
        """Get the currently active URL"""
        return MovieScraperService.BASE_WEB_URL or "unknown"
    
    async def get_featured_movies(self) -> dict:
        """Get featured movies from homepage"""
        try:
            response = await self._session.get(
                url=self.BASE_WEB_URL,
                timeout=15
            )
            
            if response.status_code != 200:
                logger.error(f"Failed to get home page, status: {response.status_code}")
                return {
                    "status": False,
                    "message": f"Failed to get home page (HTTP {response.status_code})"
                }
            
            soup = BeautifulSoup(response.text, "html.parser")
            
            # Try multiple selectors for robustness
            selectors = [
                ("div", {"class": "items featured"}),
                ("div", {"class": "items"}),
                ("section", {"class": "featured"}),
                ("div", {"id": "featured"}),
            ]
            
            featured_container = None
            for tag, attrs in selectors:
                featured_container = soup.find(tag, attrs)
                if featured_container:
                    break
            
            if not featured_container:
                logger.warning("Featured container not found")
                return {
                    "status": True,
                    "featured_movie": [],
                    "message": "No featured movies found"
                }
            
            movies = []
            articles = featured_container.find_all("article")
            
            if not articles:
                articles = featured_container.find_all("div", {"class": "poster"})
            
            for article in articles:
                try:
                    link = article.find("a")
                    if not link: continue
                    
                    url = link.get("href", "")
                    if not url: continue
                    
                    # Skip TV series for featured movies section
                    if "/tvseries/" in url:
                        continue
                    
                    title_elem = article.find("h3") or article.find("h4") or article.find("a", {"class": "title"})
                    year_elem = article.find("span", {"class": "year"}) or article.find("span")
                    poster_elem = article.find("img")
                    
                    # Parse content type from URL if possible
                    url_parts = url.split("/")
                    content_type = url_parts[3] if len(url_parts) > 3 else "movie"
                    
                    movies.append({
                        "url": url,
                        "title": title_elem.text.strip() if title_elem else "Unknown",
                        "year": year_elem.text.strip() if year_elem else "Unknown",
                        "type": content_type,
                        "poster": poster_elem.get("src", "") if poster_elem else ""
                    })
                except Exception as article_error:
                    logger.warning(f"Error parsing content item: {article_error}")
                    continue
            
            logger.info(f"Found {len(movies)} featured items")
            return {
                "status": True,
                "featured_movie": movies
            }
            
        except Exception as e:
            logger.error(f"Error fetching featured content: {e}")
            return {
                "status": False,
                "message": str(e)
            }
    
    async def search_content(self, query: str, page: int = 1) -> dict:
        """Search movies/series by query"""
        if not query or len(query.strip()) < 2:
            return {
                "status": False,
                "message": "Search query must be at least 2 characters"
            }
        
        try:
            search_url = f"{self.BASE_WEB_URL}?s={query.strip()}"
            if page > 1:
                search_url = f"{self.BASE_WEB_URL}page/{page}/?s={query.strip()}"
            
            response = await self._session.get(url=search_url, timeout=15)
            
            if response.status_code != 200:
                return {
                    "status": False,
                    "message": f"Search failed (HTTP {response.status_code})"
                }
            
            soup = BeautifulSoup(response.text, "html.parser")
            results = []
            
            # Find search results container
            search_container = soup.find("div", {"class": "search-page"}) or soup.find("div", {"class": "items"})
            
            if search_container:
                for article in search_container.find_all("article"):
                    try:
                        link = article.find("a")
                        if not link: continue
                        
                        url = link.get("href", "")
                        url_parts = url.split("/")
                        content_type = url_parts[3] if len(url_parts) > 3 else "movie"
                        
                        title_elem = article.find("h3") or article.find("h4")
                        year_elem = article.find("span", {"class": "year"})
                        poster_elem = article.find("img")
                        rating_elem = article.find("div", {"class": "rating"})
                        
                        results.append({
                            "url": url,
                            "title": title_elem.text.strip() if title_elem else "Unknown",
                            "year": year_elem.text.strip() if year_elem else "Unknown",
                            "type": content_type,
                            "poster": poster_elem.get("src", "") if poster_elem else "",
                            "rating": rating_elem.text.strip() if rating_elem else None
                        })
                    except Exception:
                        continue
            
            pagination = soup.find("div", {"class": "pagination"})
            has_next = bool(pagination and pagination.find("a", {"class": "next"})) if pagination else False
            
            return {
                "status": True,
                "query": query,
                "page": page,
                "results": results,
                "count": len(results),
                "has_next_page": has_next
            }
            
        except Exception as e:
            logger.error(f"Error searching: {e}")
            return {"status": False, "message": str(e)}

    async def get_latest_content(self, content_type: str = "all", page: int = 1) -> dict:
        """Get latest movies or series"""
        try:
            url = self.BASE_WEB_URL
            if content_type == "movie":
                url = f"{self.BASE_WEB_URL}movies/"
            elif content_type == "series":
                url = f"{self.BASE_WEB_URL}tvseries/"
            
            if page > 1:
                url = f"{url}page/{page}/"
            
            response = await self._session.get(url=url, timeout=15)
            if response.status_code != 200:
                return {"status": False, "message": f"Failed to get content (HTTP {response.status_code})"}
            
            soup = BeautifulSoup(response.text, "html.parser")
            items = []
            
            container = soup.find("div", {"id": "archive-content"}) or soup.find("div", {"class": "items"})
            
            if container:
                for article in container.find_all("article"):
                    try:
                        link = article.find("a")
                        if not link: continue
                        
                        url = link.get("href", "")
                        title_elem = article.find("h3") or article.find("h4")
                        year_elem = article.find("span", {"class": "year"})
                        poster_elem = article.find("img")
                        quality_elem = article.find("span", {"class": "quality"})
                        
                        url_parts = url.split("/")
                        item_type = url_parts[3] if len(url_parts) > 3 else "movie"

                        items.append({
                            "url": url,
                            "title": title_elem.text.strip() if title_elem else "Unknown",
                            "year": year_elem.text.strip() if year_elem else "Unknown",
                            "type": item_type,
                            "poster": poster_elem.get("src", "") if poster_elem else "",
                            "quality": quality_elem.text.strip() if quality_elem else None
                        })
                    except Exception:
                        continue
            
            pagination = soup.find("div", {"class": "pagination"})
            has_next = bool(pagination and pagination.find("a", {"class": "next"})) if pagination else False
            
            return {
                "status": True,
                "content_type": content_type,
                "page": page,
                "items": items,
                "count": len(items),
                "has_next_page": has_next
            }
            
        except Exception as e:
            logger.error(f"Error getting latest content: {e}")
            return {"status": False, "message": str(e)}

    async def get_video_info(self, url: str) -> dict:
        """Get video information from URL"""
        if not url:
            return {"status": False, "message": "URL is required"}
        
        if not self._is_valid_url(url):
            return {"status": False, "message": "Invalid URL domain"}
        
        try:
            response = await self._session.get(url=url, timeout=10)
            if response.status_code != 200:
                return {"status": False, "message": "Failed to get video data"}
            
            soup = BeautifulSoup(response.text, "html.parser")
            
            ajax_meta = soup.find("meta", {"id": "dooplay-ajax-counter"})
            if not ajax_meta:
                return {"status": False, "message": "Video ID not found"}
            
            self._video_id = ajax_meta.get("data-postid")
            
            name_meta = soup.find("meta", {"itemprop": "name"})
            self._video_name = unquote(name_meta.get("content", "video")) if name_meta else "video"
            
            poster_img = soup.find("img", {"itemprop": "image"})
            self._poster = poster_img.get("src", "") if poster_img else ""
            
            return {
                "status": True,
                "video_id": self._video_id,
                "video_name": self._video_name,
                "poster": self._poster
            }
            
        except Exception as e:
            logger.error(f"Error getting video info: {e}")
            return {"status": False, "message": str(e)}
    
    def _is_valid_url(self, url: str) -> bool:
        """Check if URL is valid for this scraper"""
        if not url.startswith("https://"): return False
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        return "idlix" in domain or domain == urlparse(self.BASE_WEB_URL).netloc
    
    async def get_embed_url(self) -> dict:
        """Get embed URL for the video"""
        if not self._video_id:
            return {"status": False, "message": "Video ID is required. Call get_video_info first."}
        
        try:
            response = await self._session.post(
                url=f"{self.BASE_WEB_URL}wp-admin/admin-ajax.php",
                data={
                    "action": "doo_player_ajax",
                    "post": self._video_id,
                    "nume": "1",
                    "type": "movie",
                }
            )
            
            if response.status_code != 200:
                return {"status": False, "message": "Failed to get embed URL"}
            
            json_response = response.json()
            if not json_response.get("embed_url"):
                return {"status": False, "message": "No embed URL in response"}
            
            # Decrypt embed URL
            self._embed_url = CryptoUtils.decrypt(
                json_response.get("embed_url"),
                decode_passphrase(
                    json_response.get("key"),
                    json.loads(json_response.get("embed_url")).get("m")
                )
            )
            
            return {"status": True, "embed_url": self._embed_url}
            
        except Exception as e:
            logger.error(f"Error getting embed URL: {e}")
            return {"status": False, "message": str(e)}
    
    async def get_m3u8_url(self) -> dict:
        """Get M3U8 streaming URL"""
        if not self._embed_url:
            return {"status": False, "message": "Embed URL is required."}
        
        try:
            embed_parsed = urlparse(self._embed_url)
            
            if "/video/" in embed_parsed.path:
                video_hash = embed_parsed.path.split("/")[2]
            elif embed_parsed.query:
                video_hash = embed_parsed.query.split("=")[1]
            else:
                return {"status": False, "message": "Could not extract video hash"}
            
            response = await self._session.post(
                url="https://jeniusplay.com/player/index.php",
                params={"data": video_hash, "do": "getVideo"},
                headers={
                    "Host": "jeniusplay.com",
                    "X-Requested-With": "XMLHttpRequest",
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                },
                data={"hash": video_hash, "r": self.BASE_WEB_URL},
            )
            
            if response.status_code != 200:
                return {"status": False, "message": "Failed to get M3U8 URL"}
            
            json_resp = response.json()
            if not json_resp.get("videoSource"):
                return {"status": False, "message": "No video source in response"}
            
            self._m3u8_url = json_resp.get("videoSource").rsplit(".", 1)[0] + ".m3u8"
            self._variant_playlist = m3u8.load(self._m3u8_url)
            
            qualities = []
            for idx, playlist in enumerate(self._variant_playlist.playlists):
                qualities.append({
                    "bandwidth": playlist.stream_info.bandwidth,
                    "resolution": f"{playlist.stream_info.resolution[0]}x{playlist.stream_info.resolution[1]}",
                    "uri": playlist.uri,
                    "id": str(idx)
                })
            
            return {
                "status": True,
                "m3u8_url": self._m3u8_url,
                "variant_playlist": qualities,
                "is_variant_playlist": len(qualities) > 1
            }
            
        except Exception as e:
            logger.error(f"Error getting M3U8 URL: {e}")
            return {"status": False, "message": str(e)}
    
    def set_m3u8_url(self, m3u8_url: str) -> None:
        """Set specific M3U8 URL"""
        if "https://jeniusplay.com" not in m3u8_url:
            self._m3u8_url = "https://jeniusplay.com" + m3u8_url
        else:
            self._m3u8_url = m3u8_url
            
    def get_current_m3u8_url(self) -> str:
        return self._m3u8_url or ""
    
    async def get_subtitle_url(self, download: bool = False) -> dict:
        """Get subtitle URL"""
        if not self._embed_url:
            return {"status": False, "message": "Embed URL is required"}
        
        try:
            embed_parsed = urlparse(self._embed_url)
            if "/video/" in embed_parsed.path:
                video_hash = embed_parsed.path.split("/")[2]
            elif embed_parsed.query:
                video_hash = embed_parsed.query.split("=")[1]
            else:
                video_hash = self._embed_url
            
            response = await self._session.post(
                url="https://jeniusplay.com/player/index.php",
                params={"data": video_hash, "do": "getVideo"},
                headers={
                    "Host": "jeniusplay.com",
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                },
                data={"hash": video_hash, "r": self.BASE_WEB_URL},
            )
            
            regex_match = re.search(r'var playerjsSubtitle = "(.*)";', response.text)
            if not regex_match:
                self._is_subtitle = False
                return {"status": False, "message": "Subtitle not found"}
            
            subtitle_url = "https://" + regex_match.group(1).split("https://")[1]
            self._is_subtitle = True
            
            if download and self._video_name:
                # Use standard requests for download stream or async equiv but simple get is fine for small sub files
                subtitle_response = requests.get(url=subtitle_url)
                vtt_filename = self._video_name.replace(" ", "_") + ".vtt"
                with open(vtt_filename, "wb") as f:
                    f.write(subtitle_response.content)
                
                self._convert_vtt_to_srt(vtt_filename)
                return {"status": True, "subtitle": self._video_name.replace(" ", "_") + ".srt"}
            
            return {"status": True, "subtitle": subtitle_url}
            
        except Exception as e:
            logger.error(f"Error getting subtitle: {e}")
            return {"status": False, "message": str(e)}

    @staticmethod
    def _convert_vtt_to_srt(vtt_file: str) -> None:
        try:
            convert_file = ConvertFile(vtt_file, "utf-8")
            convert_file.convert()
        except Exception as e:
            logger.warning(f"Failed to convert VTT to SRT: {e}")

    async def download_video(self, embed_subtitle: bool = True) -> dict:
        """Download video"""
        # Downloading is IO intensive and blocking, so we run it in a thread executor
        if not self._m3u8_url:
            return {"status": False, "message": "M3U8 URL is required"}
        
        try:
            tmp_dir = os.path.join(os.getcwd(), "tmp")
            if not os.path.exists(tmp_dir):
                os.makedirs(tmp_dir)
            
            logger.info(f"Downloading video: {self._video_name}")
            
            # Use asyncio.to_thread for blocking download
            await asyncio.to_thread(
                m3u8_To_MP4.multithread_download,
                m3u8_uri=self._m3u8_url,
                max_num_workers=10,
                mp4_file_name=self._video_name,
                mp4_file_dir=os.getcwd() + "/",
                tmpdir=tmp_dir + "/"
            )
            
            # Cleanup is fast
            shutil.rmtree(tmp_dir, ignore_errors=True)
            video_path = os.path.join(os.getcwd(), f"{self._video_name}.mp4")
            
            if embed_subtitle:
                # Embedding is also blocking/long-running
                video_path = await self._embed_subtitle(video_path)
            
            return {"status": True, "message": "Download success", "path": video_path}
            
        except Exception as e:
            logger.error(f"Error downloading video: {e}")
            return {"status": False, "message": str(e)}

    async def _embed_subtitle(self, video_path: str) -> str:
        """Embed subtitle using ffmpeg"""
        try:
            if shutil.which("ffmpeg") is None:
                logger.warning("FFMPEG not found, skipping subtitle")
                return video_path
            
            subtitle_result = await self.get_subtitle_url(download=True)
            if not subtitle_result.get("status"):
                return video_path
            
            srt_path = subtitle_result.get("subtitle")
            if not srt_path or not os.path.exists(srt_path):
                return video_path
            
            output_path = video_path.replace(".mp4", "_subbed.mp4")
            
            ffmpeg_cmd = [
                "ffmpeg", "-i", video_path, "-i", srt_path,
                "-c", "copy", "-c:s", "mov_text",
                "-metadata:s:s:0", "language=ind",
                "-y", output_path
            ]
            
            # Run blocking subprocess in thread
            result = await asyncio.to_thread(
                subprocess.run, 
                ffmpeg_cmd, 
                capture_output=True, 
                text=True
            )
            
            if result.returncode == 0 and os.path.exists(output_path):
                os.remove(video_path)
                os.rename(output_path, video_path)
                self._cleanup_subtitle_files(srt_path)
                return video_path
            
            return video_path
            
        except Exception as e:
            logger.warning(f"Subtitle embedding failed: {e}")
            return video_path

    def _cleanup_subtitle_files(self, srt_path: str) -> None:
        try:
            if os.path.exists(srt_path): os.remove(srt_path)
            vtt_path = srt_path.replace(".srt", ".vtt")
            if os.path.exists(vtt_path): os.remove(vtt_path)
        except Exception:
            pass
