import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import boto3
import httpx
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.request_handler import (
    SmallWebRTCPatchRequest,
    SmallWebRTCRequest,
    SmallWebRTCRequestHandler,
)

from recording import CallRecording
from settings import Settings


def create_app() -> FastAPI:
    settings = Settings()
    handler = SmallWebRTCRequestHandler()
    owners: dict[str, int] = {}
    recordings: dict[UUID, CallRecording] = {}
    s3 = None
    if settings.s3_access_key_id and settings.s3_secret_access_key:
        s3 = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key_id.get_secret_value(),
            aws_secret_access_key=settings.s3_secret_access_key.get_secret_value(),
            region_name="us-east-1",
            config=Config(
                connect_timeout=2,
                read_timeout=10,
                retries={"max_attempts": 1},
                s3={"addressing_style": "path"},
            ),
        )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            if s3 is not None:
                try:
                    await asyncio.to_thread(s3.head_bucket, Bucket=settings.s3_bucket)
                except ClientError as error:
                    if error.response.get("Error", {}).get("Code") in ("404", "NoSuchBucket"):
                        await asyncio.to_thread(s3.create_bucket, Bucket=settings.s3_bucket)
                except BotoCoreError:
                    pass
            yield
        finally:
            await handler.close()

    app = FastAPI(lifespan=lifespan)

    async def authorize(
        authorization: Annotated[str | None, Header()] = None,
    ) -> tuple[int, str, str, str]:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Voice token required")
        try:
            async with httpx.AsyncClient(
                base_url=settings.backend_url, timeout=5
            ) as api:
                response = await api.get(
                    "/auth/me", headers={"Authorization": authorization}
                )
            if response.status_code in (401, 403):
                raise HTTPException(401, "Invalid or expired voice token")
            response.raise_for_status()
            account = response.json()
            return int(account["id"]), authorization, account["name"], account.get("gender", "")
        except httpx.HTTPError as exc:
            raise HTTPException(503, "Account service unavailable") from exc

    Identity = Annotated[tuple[int, str, str, str], Depends(authorize)]

    @app.get("/api/offer/{call_id}/review")
    async def review_status(call_id: UUID, identity: Identity):
        user_id = identity[0]
        recording = recordings.get(call_id)
        if recording and recording.user_id == user_id:
            return {"eligible": recording.eligible}
        if s3 is not None:
            try:
                await asyncio.to_thread(
                    s3.head_object,
                    Bucket=settings.s3_bucket,
                    Key=f"recordings/{user_id}/{call_id}.wav",
                )
                return {"eligible": True}
            except ClientError as error:
                if error.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey"):
                    raise HTTPException(503, "Recording storage unavailable") from error
        path = settings.call_recordings_dir / str(user_id) / f"{call_id}.wav"
        return {"eligible": path.is_file()}

    @app.post("/api/offer")
    async def offer(
        request: SmallWebRTCRequest,
        background: BackgroundTasks,
        identity: Identity,
    ):
        from bot import run_conversation

        user_id, authorization, name, gender = identity
        if request.pc_id and owners.get(request.pc_id) != user_id:
            raise HTTPException(404, "Peer connection not found")

        async def connected(connection: SmallWebRTCConnection):
            owners[connection.pc_id] = user_id

            @connection.event_handler("closed")
            async def remove_peer(peer: SmallWebRTCConnection):
                owners.pop(peer.pc_id, None)

            recording = CallRecording(
                settings.call_recordings_dir, user_id, s3, settings.s3_bucket if s3 else None
            )
            recordings[recording.id] = recording

            async def run_call():
                try:
                    await run_conversation(connection, settings, authorization, name, gender, recording)
                finally:
                    try:
                        await asyncio.to_thread(recording.finish)
                    finally:
                        recordings.pop(recording.id, None)

            background.add_task(run_call)

        # The SDK logs the request on negotiation failure. Pass only signaling data.
        signaling = SmallWebRTCRequest(
            sdp=request.sdp,
            type=request.type,
            pc_id=request.pc_id,
            restart_pc=request.restart_pc,
        )
        return await handler.handle_web_request(signaling, connected)

    @app.patch("/api/offer")
    async def ice_candidate(request: SmallWebRTCPatchRequest, identity: Identity):
        if owners.get(request.pc_id) != identity[0]:
            raise HTTPException(404, "Peer connection not found")
        await handler.handle_patch_request(request)
        return {"status": "success"}

    return app
