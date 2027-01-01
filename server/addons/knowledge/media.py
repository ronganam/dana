"""Media of knowledge entries: a link saved into a project is downloaded
(yt-dlp), transcribed and summarised in the background, and the result is
stored on the entry; the files live in ``paths.MEDIA_DIR`` and are served at
``/media/<file>`` only to someone who can see the entry (:func:`file_for`).

Processing runs as the user who owns the entry (the owner of its project), so
the model calls it makes are attributed to them (docs/usage.md). The download
is restricted (core/outbound.py) unless both the user who last set the link
(``entries.url_set_by``) and the one who asked for it have ``manage_server``, the
link was not set in work for a connected app or a turn that read others' words
(``url_set_by`` is then empty, and the ``url`` column is the app's: restricted for
good, whoever presses Retry), and the work that asks is not such work either. What
the pipeline fills from a link an app set (summary, transcript, the media's tags and
title) is marked as that app's words (core/authorship.py), and its model calls run
inside the app's call, so they count against the app's limits.
"""

import asyncio
import json
import logging
import os
import signal
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from core import authorship, budget, llm, outbound, paths, users
from core.db import connection
from core.text import untrusted
from core.users import User
from addons.knowledge.values import TEXT_COLUMNS, clean_str, loads_json

logger = logging.getLogger(__name__)

MEDIA_DIR = str(paths.MEDIA_DIR)
# The URL prefix stored in entries.media_path.
URL_PREFIX = "/media/"

# A file no entry names is removed once it is this old, in seconds (a download may still be making a newer one).
SWEEP_AFTER = 24 * 3600

# Background tasks still running (a reference keeps each one alive).
_tasks: Set["asyncio.Task[None]"] = set()

_SUMMARY_SCHEMA = {"type": "object", "properties": {
    "summary": {"type": "string"},
    "tags": {"type": "array", "items": {"type": "string"}}}, "required": ["summary", "tags"]}

# What a restricted download may fetch: plain http(s), HLS and DASH segments, which yt-dlp fetches itself through
# its proxy (never ffmpeg's rtmp / rtsp / mms, which would not go through it).
_THROUGH_PROXY = "[protocol~='^(https?|m3u8_native|http_dash_segments)(\\+(https?|m3u8_native|http_dash_segments))*$']"
LOCAL_ONLY = "file,crypto,data"


def ytdlp_command(url: str, output_template: str, proxy: Optional[str]) -> list:
    """yt-dlp's arguments. ``proxy`` (a restricted download: :class:`core.outbound.Gate`'s address): every
    request through it, site extractors only, formats it can fetch through the proxy only, and ffmpeg (merging)
    reading local files only. The URL comes after ``--`` (never read as an option)."""
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "--max-filesize", "50M",  # Prevent massive downloads
        "-S", "res:720,ext:mp4:m4a",  # Prefer mp4 video, m4a audio
        "--no-check-certificates",
        "--write-comments",
        "--print-json",
        "--extractor-args", "tiktok:api_hostname=api16-normal-c-useast1a.tiktokv.com;app_info=7355728856979392262",
        "-o", output_template,
    ]
    if proxy:
        cmd += ["--ignore-config", "--proxy", proxy, "--use-extractors", "default,-generic",
                "-f", f"bv*{_THROUGH_PROXY}+ba{_THROUGH_PROXY}/b{_THROUGH_PROXY}",
                "--ppa", f"ffmpeg_i:-protocol_whitelist {LOCAL_ONLY}"]
    return cmd + ["--", url]


def proxied_env(proxy: str) -> Dict[str, str]:
    """The environment of a restricted download: the gate as every proxy (ffmpeg and yt-dlp's helpers read them),
    with no host exempt."""
    env = {k: v for k, v in os.environ.items() if k.lower() not in ("no_proxy", "http_proxy", "https_proxy",
                                                                    "all_proxy", "ftp_proxy")}
    for key in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env[key] = proxy
    return env


# The most a restricted download may take, all of it (yt-dlp and the ffmpeg it starts); then its process tree is
# killed and the gate closed. Generous: a long video over a slow line fits.
RESTRICTED_SECONDS = 30 * 60


class TooLong(Exception):
    """A restricted download ran past :data:`RESTRICTED_SECONDS` (its process tree was killed)."""


async def _bounded(command: list, env: Dict[str, str], seconds: float) -> Tuple[int, bytes, bytes]:
    """Run ``command`` in a process group of its own; its exit code and output, or :class:`TooLong` once
    ``seconds`` pass, the whole group killed (yt-dlp and every ffmpeg it started)."""
    process = await asyncio.create_subprocess_exec(*command, env=env, stdout=asyncio.subprocess.PIPE,
                                                   stderr=asyncio.subprocess.PIPE, start_new_session=True)
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=seconds)
    except (asyncio.TimeoutError, asyncio.CancelledError) as e:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        await process.wait()
        if isinstance(e, asyncio.CancelledError):
            raise
        raise TooLong(f"the download took more than {seconds:.0f} seconds") from None
    return process.returncode if process.returncode is not None else -1, stdout, stderr


async def download_and_process_media(url: str, restricted: bool) -> dict:
    """
    Downloads media from a URL using yt-dlp, extracts metadata, 
    and attempts to transcribe the audio if present.
    Returns a dict with: {'media_path': str, 'transcript': str, 'title': str, 'author': str}

    ``restricted`` (a link someone without ``manage_server`` chose or asked
    for; core/outbound.py): the URL must be on the public internet, and
    yt-dlp runs through :class:`core.outbound.Gate`, which checks every
    connection it makes (redirects, CDNs, a second lookup of the name) as it
    is made, with site extractors only (:func:`ytdlp_command`). Unrestricted,
    the download is as it always was. A restricted one has a total time limit (:data:`RESTRICTED_SECONDS`):
    past it, its process tree is killed and the gate closed.
    """
    if restricted:
        try:
            await outbound.check_public_url(url)
        except outbound.Refused as e:
            logger.warning(f"Link download refused: {e}")
            return {"error": "Download refused", "details": str(e)}
    try:
        # Create a unique filename base
        file_id = str(uuid.uuid4())
        output_template = os.path.join(MEDIA_DIR, f"{file_id}.%(ext)s")
        if restricted:  # every connection through the gate: checked where it is made (core/outbound.py)
            try:
                async with outbound.Gate() as gate:  # closed on the way out, the time limit's too
                    returncode, stdout, stderr = await _bounded(
                        ytdlp_command(url, output_template, gate.url), proxied_env(gate.url), RESTRICTED_SECONDS)
            except TooLong as e:
                logger.warning(f"Link download stopped: {e}")
                return {"error": "Download took too long", "details": str(e)}
        else:
            process = await asyncio.create_subprocess_exec(
                *ytdlp_command(url, output_template, None),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            stdout, stderr = await process.communicate()
            returncode = process.returncode
        
        if returncode != 0:
            err_msg = stderr.decode('utf-8').strip()
            logger.error(f"yt-dlp failed for {url} with exit code {returncode}:\nSTDERR:\n{err_msg}")
            return {"error": "Download failed", "details": err_msg}
            
        # Parse JSON info from yt-dlp stdout
        info = {}
        for line in stdout.decode().strip().split('\n'):
            try:
                info = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
                
        ext = info.get("ext", "mp4")
        media_path = os.path.join(MEDIA_DIR, f"{file_id}.{ext}")
        relative_path = f"{URL_PREFIX}{file_id}.{ext}"
        
        title = info.get("title", "")
        author = info.get("uploader", info.get("channel", ""))
        
        # Extract top comments if available
        raw_comments = info.get("comments") or []
        comments = []
        for c in raw_comments[:10]:
            if isinstance(c, dict) and c.get("text"):
                c_author = c.get("author") or "Anonymous"
                comments.append({"author": c_author, "text": c.get("text")})
        
        summary = ""
        tags = []
        transcript = ""
        
        # Try to transcribe & summarize if it's a video/audio file
        if os.path.exists(media_path):
            try:
                # We extract audio to a temporary wav/mp3 to transcribe
                audio_tmp = os.path.join(MEDIA_DIR, f"{file_id}_audio.mp3")
                ffmpeg_cmd = [  # the downloaded file only: a playlist inside it reaches no network
                    "ffmpeg", "-y", "-protocol_whitelist", LOCAL_ONLY, "-i", media_path, 
                    "-vn", "-acodec", "libmp3lame", "-q:a", "5", 
                    audio_tmp
                ]
                ff_process = await asyncio.create_subprocess_exec(
                    *ffmpeg_cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                await ff_process.communicate()
                
                if ff_process.returncode == 0 and os.path.exists(audio_tmp):
                    with open(audio_tmp, "rb") as f:
                        audio_bytes = f.read()
                    
                    transcript = await llm.transcribe(audio_bytes, "audio/mp3", purpose="media_summary", source="app")
                    os.remove(audio_tmp)
                    
                    # Generate AI summary and tags from transcript / title
                    if transcript.strip() or title.strip():
                        prompt = (
                            "Analyze this media title and transcript. Return JSON with two fields:\n"
                            "1. 'summary': A concise 1-2 sentence summary of what this video/media is about (in the same language as the transcript).\n"
                            "2. 'tags': 2-5 short relevant category/topic labels in the same language "
                            "(e.g. ['דולומיטים', 'קרוואן', 'איטליה', 'טיולים'] or ['Food', 'Rome', 'Pasta']).\n\n"
                            + untrusted("the media (its title and transcript)", f"Title: {title}\nTranscript: {transcript}")
                        )
                        try:
                            parsed = await llm.complete_json(prompt, _SUMMARY_SCHEMA, job="chat", purpose="media_summary", source="app")
                            summary = parsed.get("summary", "")
                            tags = parsed.get("tags", [])
                            if not isinstance(tags, list):
                                tags = [str(tags)]
                        except Exception as se:
                            logger.warning(f"Failed to generate AI summary/tags for {url}: {se}")
            except (llm.TranscriptionUnavailable, budget.Paused) as e:
                logger.info(f"Media {media_path} kept without a transcript: {e}")
            except Exception as e:
                logger.error(f"Failed to transcribe media {media_path}: {e}")
                
        return {
            "media_path": relative_path,
            "transcript": transcript,
            "summary": summary,
            "tags": tags,
            "title": title,
            "author": author,
            "comments": comments
        }
    except Exception as e:
        logger.error(f"Exception in download_and_process_media for {url}: {e}")
        return {"error": str(e)}


def apply_media_result(entry_id: str, url: str, result: Dict[str, Any]) -> bool:
    """Store what the media/download pipeline made of ``url`` on an entry. False, and nothing stored, when the
    entry is gone or has another link by now."""
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")  # the link does not change between the look and the write
        # scoped: the media pipeline's own entry, processed as its owner (process_knowledge_media)
        row = conn.execute("SELECT title, tags, url, app_text, written_by_app FROM entries WHERE id = ?",
                           (entry_id,)).fetchone()
        if row is None or (row["url"] or "") != (url or ""):
            return False
        # What the link brings in is the words of whoever chose the link: an app's, when it set it.
        found = authorship.marks(row, TEXT_COLUMNS)
        app = found.get("url", "")

        media_tags = result.get("tags") or []
        media_tags = media_tags if isinstance(media_tags, list) else []
        merged_tags = loads_json(row["tags"], []) + [str(t) for t in media_tags]
        merged_tags = list(dict.fromkeys(merged_tags))  # de-dupe, preserve order

        conn.execute(
            # scoped: the media pipeline's own entry, processed as its owner (process_knowledge_media)
            """
            UPDATE entries
            SET media_path = ?, transcript = ?, summary = ?, tags = ?, comments = ?,
                source_author = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                result.get("media_path"),
                result.get("transcript"),
                result.get("summary"),
                json.dumps(merged_tags),
                json.dumps(result.get("comments") or []),
                result.get("author"),
                entry_id,
            ),
        )
        # Only adopt the real media title when the entry has none yet.
        adopt = clean_str(row["title"]) == "" and bool(result.get("title"))
        if adopt:
            # scoped: the media pipeline's own entry, processed as its owner (process_knowledge_media)
            conn.execute("UPDATE entries SET title = ? WHERE id = ?", (result["title"], entry_id))
        if app:
            filled = [c for c in ("summary", "transcript") if result.get(c)] + (["tags"] if media_tags else [])
            stored = authorship._stored({**found, **{c: app for c in filled + (["title"] if adopt else [])}})
            # scoped: the media pipeline's own entry, processed as its owner (process_knowledge_media)
            conn.execute("UPDATE entries SET app_text = ?, written_by_app = ? WHERE id = ?",
                         (stored[authorship.MARKS], stored[authorship.SUMMARY], entry_id))
        conn.commit()
    return True


def owner_of_entry(entry_id: str) -> Optional[User]:
    with connection() as conn:
        row = conn.execute("SELECT user_id FROM entries WHERE id = ?", (entry_id,)).fetchone()
    return users.get(row["user_id"]) if row else None


def _link_of_entry(entry_id: str) -> Optional[Tuple[Optional[str], Optional[User]]]:
    """``(url, who last set it)`` of an entry (None: no such entry; the user
    None: unknown, e.g. removed since)."""
    with connection() as conn:
        # scoped: the pipeline reads its entry's link before acting as the entry's owner
        row = conn.execute("SELECT url, url_set_by FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if row is None:
        return None
    return row["url"], users.get(row["url_set_by"]) if row["url_set_by"] else None


def _url_app(entry_id: str) -> str:
    """The connected app that set the entry's link ('' when the user did)."""
    with connection() as conn:
        # scoped: the pipeline reads its entry's link before acting as the entry's owner
        row = conn.execute("SELECT app_text, written_by_app FROM entries WHERE id = ?", (entry_id,)).fetchone()
    return authorship.marks(row, TEXT_COLUMNS).get("url", "") if row is not None else ""


async def process_knowledge_media(entry_id: str, url: str, requester: User) -> None:
    """Download media for a URL and enrich the entry, as the entry's owner.

    The download is restricted (core/outbound.py) whenever the user who last
    set the entry's URL (``url_set_by``; unknown counts as restricted) or
    ``requester`` (who saved or retried it) lacks ``manage_server``: whoever
    presses Retry, a link a member chose is never fetched unrestricted. A URL
    that is no longer the entry's is not processed, and what it brought is dropped
    when the link changed while it was downloading (a newer change replaced it)."""
    owner = owner_of_entry(entry_id)
    link = _link_of_entry(entry_id)
    if owner is None or link is None:
        logger.warning("Media processing skipped: entry %s is gone or has no owner", entry_id)
        return
    stored_url, setter = link
    if (stored_url or "") != (url or ""):
        logger.info("Media processing skipped: the URL of entry %s changed since it was requested", entry_id)
        return
    restricted = (not outbound.trusted(requester) or setter is None or not outbound.trusted(setter)
                  or bool(_url_app(entry_id)))
    with users.acting_as(owner):
        try:
            result = await download_and_process_media(url, restricted)
            if "error" in result:
                logger.error(
                    "Background media processing failed for %s (URL: %s): %s",
                    entry_id, url, result.get("details", result["error"]),
                )
                return
            if not apply_media_result(entry_id, url, result):
                logger.info("Media of entry %s dropped: its URL changed, or it went, during the download", entry_id)
                if result.get("media_path"):
                    (Path(MEDIA_DIR) / os.path.basename(result["media_path"])).unlink(missing_ok=True)
        except Exception as e:
            logger.error("Error in process_knowledge_media for %s: %s", entry_id, e, exc_info=True)


def start_processing(entry_id: str, url: str, requester: User) -> "asyncio.Task[None]":
    """Start :func:`process_knowledge_media` in the background (``requester``:
    who saved or retried the link)."""
    task = asyncio.create_task(process_knowledge_media(entry_id, url, requester))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


def of_user(user: User) -> List[Path]:
    """The media files of the entries that go when ``user`` is removed from Dana, but one an entry that stays names too."""
    from addons.knowledge import entries  # entries → media
    with connection() as conn:
        rows = conn.execute(f"SELECT DISTINCT e.media_path FROM entries e WHERE e.media_path LIKE ? AND {entries.GOES_WITH_USER} "
                            "AND NOT EXISTS (SELECT 1 FROM entries o LEFT JOIN projects p ON p.id = o.project_id "
                            "WHERE o.media_path = e.media_path AND o.user_id != ? AND COALESCE(p.user_id, '') != ?)",
                            (URL_PREFIX + "%", user.id, user.id, user.id, user.id)).fetchall()
    names = [r["media_path"][len(URL_PREFIX):] for r in rows]
    return [Path(MEDIA_DIR) / name for name in names if name and name == os.path.basename(name)]


def sweep() -> int:
    """Remove the files in :data:`MEDIA_DIR` that no entry of anyone names any more (the entry was deleted, its link
    changed or processed again, a download failed) and that are older than :data:`SWEEP_AFTER`. Returns how many."""
    with connection() as conn:
        rows = conn.execute(
            # scoped: every user's entries, as the files are the server's; only the files' names are read
            "SELECT media_path FROM entries WHERE COALESCE(media_path, '') != ''").fetchall()
    named = {os.path.basename(r["media_path"]).split(".")[0] for r in rows}
    folder, gone = Path(MEDIA_DIR), 0
    for path in folder.iterdir() if folder.is_dir() else ():
        try:
            if path.is_file() and path.name.split(".")[0] not in named and time.time() - path.stat().st_mtime > SWEEP_AFTER:
                path.unlink()
                gone += 1
        except OSError as e:
            logger.warning(f"Could not remove the media file {path.name}: {e}")
    if gone:
        logger.info(f"Removed {gone} media file(s) no entry has")
    return gone


def file_for(visible_where: str, args: list, name: str) -> Optional[Path]:
    """The stored media file ``name`` when an entry matching ``visible_where``
    (a condition on ``entries``, no alias, with its ``args``) points at it;
    None for anything else (a path, a file no visible entry has)."""
    if not name or name != os.path.basename(name) or name.startswith("."):
        return None
    with connection() as conn:
        # scoped: visible_where is the caller's entries.visible_sql clause
        row = conn.execute(f"SELECT 1 FROM entries WHERE media_path = ? AND {visible_where} LIMIT 1",
                           (URL_PREFIX + name, *args)).fetchone()
    if row is None:
        return None
    path = Path(MEDIA_DIR) / name
    return path if path.is_file() else None
