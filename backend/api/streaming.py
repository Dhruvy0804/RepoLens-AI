"""SSE transport over the same pipeline and persistence used by JSON analysis."""
import asyncio
import json
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from api.schemas import AnalyzeRequest
from api.routes import _pipeline, _result_to_response, _analysis_kwargs
from storage.database import SessionLocal, Database

stream_router = APIRouter()


def _sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@stream_router.post("/repositories/analyze/stream")
async def analyze_stream(request: AnalyzeRequest):
    async def generator():
        loop = asyncio.get_running_loop()
        events = asyncio.Queue()

        def progress(data):
            loop.call_soon_threadsafe(events.put_nowait, ("progress", data))

        def run():
            try:
                with SessionLocal() as db:
                    result = _pipeline.analyze(**_analysis_kwargs(request), on_progress=progress,
                                               memory_store=Database(db))
                    Database(db).save_analysis(result.analysis_id, result.model_dump(mode="json"))
                payload = _result_to_response(result).model_dump(mode="json")
                loop.call_soon_threadsafe(events.put_nowait, ("completed", {"result": payload}))
            except Exception as exc:
                loop.call_soon_threadsafe(events.put_nowait, ("error", {"message": str(exc)}))

        task = asyncio.create_task(asyncio.to_thread(run))
        yield _sse("started", {"message": "Analysis started."})
        while True:
            try:
                event, data = await asyncio.wait_for(events.get(), timeout=10)
            except asyncio.TimeoutError:
                yield ": ping\n\n"
                continue
            yield _sse(event, data)
            if event in ("completed", "error"):
                break
        await task

    return StreamingResponse(generator(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
