import os
import subprocess
import uuid
from pathlib import Path
from typing import Dict

import aiofiles
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse

app = FastAPI(title="Video to RTSP")

UPLOAD_DIR = Path("/uploads")
UPLOAD_DIR.mkdir(exist_ok=True)

MEDIAMTX_HOST = os.getenv("MEDIAMTX_HOST", "mediamtx")
MEDIAMTX_PORT = os.getenv("MEDIAMTX_PORT", "8554")
PUBLIC_HOST = os.getenv("PUBLIC_HOST", "localhost")

# stream_id -> {filename, stream_name, rtsp_url, process, file_path}
streams: Dict[str, dict] = {}


@app.get("/", response_class=HTMLResponse)
async def index():
    async with aiofiles.open("templates/index.html") as f:
        return await f.read()


@app.post("/upload")
async def upload_video(file: UploadFile = File(...)):
    stream_id = str(uuid.uuid4())[:8]
    stream_name = f"stream_{stream_id}"

    # Save file
    safe_name = Path(file.filename).name
    file_path = UPLOAD_DIR / f"{stream_id}_{safe_name}"
    async with aiofiles.open(file_path, "wb") as f:
        while chunk := await file.read(1024 * 1024):  # 1 MB chunks
            await f.write(chunk)

    rtsp_internal = f"rtsp://{MEDIAMTX_HOST}:{MEDIAMTX_PORT}/{stream_name}"
    rtsp_public = f"rtsp://{PUBLIC_HOST}:{MEDIAMTX_PORT}/{stream_name}"

    # Stream video on loop via FFmpeg → mediamtx
    cmd = [
        "ffmpeg",
        "-re",                          # read at native frame rate
        "-stream_loop", "-1",           # loop forever
        "-i", str(file_path),
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-tune", "zerolatency",
        "-c:a", "aac",
        "-f", "rtsp",
        "-rtsp_transport", "tcp",
        rtsp_internal,
    ]

    process = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    streams[stream_id] = {
        "filename": safe_name,
        "stream_name": stream_name,
        "rtsp_url": rtsp_public,
        "process": process,
        "file_path": str(file_path),
    }

    return JSONResponse({
        "stream_id": stream_id,
        "filename": safe_name,
        "rtsp_url": rtsp_public,
    })


@app.get("/streams")
async def list_streams():
    result = []
    for sid, s in streams.items():
        status = "running" if s["process"].poll() is None else "stopped"
        result.append({
            "stream_id": sid,
            "filename": s["filename"],
            "stream_name": s["stream_name"],
            "rtsp_url": s["rtsp_url"],
            "status": status,
        })
    return result


@app.delete("/streams/{stream_id}")
async def stop_stream(stream_id: str):
    if stream_id not in streams:
        raise HTTPException(status_code=404, detail="Stream not found")
    s = streams.pop(stream_id)
    s["process"].terminate()
    return {"message": "Stream stopped"}
