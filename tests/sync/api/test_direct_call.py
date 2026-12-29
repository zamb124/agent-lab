"""Direct media and SFU handover via the production TypeScript transport and real Sync/LiveKit."""

import asyncio
import json
import shutil
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from playwright.async_api import Browser, Page, async_playwright

from apps.sync.services.livekit_client import livekit_client
from tests.fixtures.shared_setup import exclusive_slot
from tests.sync.api._helpers import seed_namespace_via_repo
from tests.sync.api._realtime_helpers import http_frontend, http_owner
from tests.sync.conftest import require_sync_di

_API = "/sync/api/v1/calls"
_ROOT = Path(__file__).resolve().parents[3]


async def _connect(browser: Browser, client: httpx2.AsyncClient, call_id: str, script: Path) -> Page:
    base = f"{_API}/{call_id}"
    bundle = (await client.get(f"{base}/token")).raise_for_status().json()
    assert bundle["direct_peer"]
    assert not bundle["speech_to_chat"]
    assert bundle["recording_id"] is None

    async def authorize(mode: str, sid: str, peer: str | None = None) -> bool:
        response = await client.post(f"{base}/media", json={
            "call_id": call_id, "mode": mode, "participant_sid": sid, "peer_sid": peer,
        })
        return response.raise_for_status().json()["mode"] == "p2p"

    # Grant access to Chromium's synthetic tracks in this isolated context. Without
    # a media grant host candidates depend on multicast DNS on the runner's LAN.
    page = await browser.new_page(permissions=["microphone", "camera"])
    page.set_default_timeout(10000)
    await page.goto("http://127.0.0.1:9005/")
    await page.expose_function("authorize", authorize)
    await page.add_script_tag(path=_ROOT / "node_modules/livekit-client/dist/livekit-client.umd.js")
    await page.add_script_tag(path=script)
    await page.evaluate("""async ({livekit_url, token, direct_peer, device_proof, ice}) => {
        window.deviceProof = device_proof;
        const sdk = window.LivekitClient;
        window.room = new sdk.Room({dynacast: true, adaptiveStream: true});
        await room.connect(livekit_url.replace(/^http/, 'ws'), token);
        window.routes = [];
        window.transport = [];
        const started = performance.now();
        const observe = pc => {
            window.candidatesBeforeOffer = media.candidates.length;
            const state = event => transport.push([
                Math.round(performance.now() - started), event.type, pc.signalingState, pc.iceGatheringState,
                pc.iceConnectionState, pc.connectionState, media.candidateCount,
            ]);
            for (const name of ['connectionstatechange', 'iceconnectionstatechange',
                'icegatheringstatechange', 'signalingstatechange']) pc.addEventListener(name, state);
        };
        const stun = ice ? ice.uris.filter(url => url.startsWith('stun:')) : [];
        window.media = new SyncMedia.DirectCall(sdk, room, direct_peer, stun, {
            authorize: window.authorize,
            changed: () => {
                if (media.route === routes.at(-1)) return;
                routes.push(media.route);
                if (media.route === 'connecting') observe(media.pc);
            },
            failed: () => routes.push('failed'),
        });
        window.received = [];
        room.on(sdk.RoomEvent.TrackSubscribed, track => {
            const el = track.attach();
            el.muted = true;
            document.body.append(el);
            received.push(track);
        });
        await media.device('audio', true, {});
        await media.device('video', true, {});
        window.sources = [...media.local.values()].map(t => t.mediaStreamTrack);
        window.frames = async () => {
            const reports = media.route === 'direct' ? [await media.pc.getStats()]
                : await Promise.all(received.map(t => t.getRTCStatsReport()));
            const counts = { video: 0, audio: 0 };
            for (const report of reports) for (const stat of report?.values() ?? []) {
                if (stat.type !== 'inbound-rtp') continue;
                if (stat.kind === 'video') counts.video += stat.framesDecoded;
                if (stat.kind === 'audio') counts.audio += stat.packetsReceived;
            }
            return counts;
        };
    }""", bundle)
    return page


async def _assert_media(page: Page, route: str, *, muted: bool = False) -> None:
    await page.wait_for_function(
        "route => media.route === route || routes.includes('failed') || media.route === 'sfu'",
        arg=route, timeout=18000,
    )
    assert await page.evaluate("media.route") == route, await page.evaluate("JSON.stringify({routes, transport})")
    await _assert_frames(page, 4, muted=muted)


async def _assert_frames(page: Page, video: int, *, muted: bool = False) -> None:
    initial = await page.evaluate("frames()")
    async with asyncio.timeout(15):
        while True:
            observed = await page.evaluate("frames()")
            if muted:
                assert initial["audio"] == observed["audio"] == 0
            if observed["video"] >= initial["video"] + video and (muted or observed["audio"] > initial["audio"] + 5):
                return
            await asyncio.sleep(0.1)


async def _measure_media(pair: tuple[Page, Page], room: str, *, direct: bool, folder: Path) -> None:
    """Compare outbound RTP payloads to the publisher list observed by the SFU."""
    di = require_sync_di()
    lk = livekit_client(di.call_recording_service.calls, di.billing_service)

    async def sample(page: Page) -> dict[str, int]:
        return await page.evaluate("""async () => {
            const pubs = [...room.localParticipant.trackPublications.values()];
            const reports = media.route === 'direct' ? [await media.pc.getStats()]
                : await Promise.all(pubs.map(p => p.track.getRTCStatsReport()));
            const totals = {audio: 0, video: 0};
            const seen = new Set();
            for (const report of reports) for (const stat of report.values()) {
                if (stat.type !== 'outbound-rtp' || seen.has(stat.id)) continue;
                seen.add(stat.id);
                totals[stat.kind] += stat.bytesSent;
            }
            return totals;
        }""")

    start = await asyncio.gather(*(sample(page) for page in pair))
    roster = await lk.participants(room)
    assert len(roster) == 2
    counts = [len(user.tracks) for user in roster]
    assert counts == ([0, 0] if direct else [2, 2])
    await asyncio.sleep(2)
    end = await asyncio.gather(*(sample(page) for page in pair))
    delta = [{kind: last[kind] - first[kind] for kind in ("audio", "video")}
             for first, last in zip(start, end, strict=True)]
    assert all(min(device.values()) > 0 for device in delta), delta
    assert [len(user.tracks) for user in await lk.participants(room)] == counts
    name = "direct" if direct else "sfu"
    (folder / f"{name}-rtp.json").write_text(json.dumps({"bytes": delta, "sfu_tracks": counts}))


async def _deliver_ice_first(pair: tuple[Page, Page]) -> Page:
    """Hold only the outbound SDP until an actual native ICE candidate has been sent."""
    left, right = pair
    offerer, answerer = pair if await left.evaluate("media.sid") < await right.evaluate("media.sid") else (right, left)
    await offerer.evaluate("""() => {
        const send = media.send.bind(media);
        let release;
        const firstCandidate = new Promise(resolve => { release = resolve; });
        media.send = async (kind, data) => {
            if (kind === 'offer') await firstCandidate;
            await send(kind, data);
            if (kind === 'candidate') release();
        };
    }""")
    return answerer


async def _pressure_signals(page: Page, *, drain: bool) -> None:
    """Inject a synchronous burst into the SDK listener, then use real signalling for the handoff."""
    result = await page.evaluate("""async drain => {
        await media.queue;
        const peer = room.remoteParticipants.get(media.peer);
        const duplicate = new TextEncoder().encode(JSON.stringify({
            kind: 'devices', sequence: media.received, from: peer.sid, to: media.sid,
            data: {audio: false, video: false},
        }));
        let peak = 0;
        let count = 0;
        let accepted = 0;
        while (media.route === 'direct' && count < 300) {
            accepted = media.signalCount;
            room.emit(LivekitClient.RoomEvent.DataReceived, duplicate, peer, undefined, 'sync.media.v1');
            ++count;
            peak = Math.max(peak, media.pendingSignals);
            if (drain) await media.queue;
        }
        const route = media.route;
        await media.queue;
        return {count, peak, accepted, route, pending: media.pendingSignals, receiving: {...media.receiving}};
    }""", drain)
    assert result["route"] == "switching", result
    assert result["pending"] == 0
    assert result["receiving"] == {"audio": True, "video": True}
    if drain:
        assert result["peak"] == 1 and result["accepted"] == 128, result
    else:
        assert result["peak"] == 80 and result["count"] == 81


async def _replay_old_controls(sender: Page, receiver: Page) -> None:
    """Deliver real ordered LiveKit data before the next valid device announcement."""
    sequence = await receiver.evaluate("media.received")
    assert sequence > 0
    await sender.evaluate("""async previous => {
        const writer = new TextEncoder();
        const signal = {kind: 'server', data: null, from: media.sid, to: media.peerSid, sequence: previous};
        const stale = [
            signal,
            {...signal, sequence: previous + 500, from: 'old-device'},
            {...signal, sequence: previous + 501, to: 'previous-peer'},
        ];
        for (const packet of stale) {
            await room.localParticipant.publishData(writer.encode(JSON.stringify(packet)), {
                topic: 'sync.media.v1', reliable: true, destinationIdentities: [media.peer],
            });
        }
    }""", sequence)


async def _approve_recording(b: httpx2.AsyncClient, call_id: str, peer: Page) -> str:
    request_id = str(uuid4())
    device = await peer.evaluate("({proof: deviceProof, participant_sid: room.localParticipant.sid})")
    decision = await b.post(
        f"{_API}/join/{call_id}/device",
        json={**device, "action": "approve_recording", "request_id": request_id},
    )
    assert decision.status_code == 204
    return request_id


async def _record_meeting(
    a: httpx2.AsyncClient, b: httpx2.AsyncClient, call_id: str, channel_id: str, peer: Page, guest_token: str, tmp_path: Path,
) -> None:
    base = f"{_API}/{call_id}"
    url = f"{base}/recording/start"
    assert (await a.post(url)).status_code == 403
    assert (await b.post(url)).status_code == 403
    request_id = await _approve_recording(b, call_id, peer)
    start = f"{url}?request_id={request_id}"
    attempts = await asyncio.gather(a.post(start), a.post(start))
    assert sorted(result.status_code for result in attempts) == [200, 403]
    recording = next(result.json() for result in attempts if result.status_code == 200)
    assert recording["status"] == "recording" and recording["provider_job_id"]
    assert recording["raw_file_id"] is None
    await peer.wait_for_function(
        "id => room.isRecording && JSON.parse(room.metadata).recording_id === id",
        arg=recording["recording_id"], timeout=25000,
    )
    await _assert_frames(peer, 120)
    stop = f"{base}/recording/stop"
    stops = await asyncio.gather(a.post(stop), a.post(stop))
    assert sorted(result.status_code for result in stops) == [200, 404]
    stopped = next(result.json() for result in stops if result.status_code == 200)
    assert stopped["status"] == "finalizing" and stopped["raw_file_id"] is None
    await peer.wait_for_function("() => JSON.parse(room.metadata).recording_id === null")
    assert (await a.post(start)).status_code == 403
    async with asyncio.timeout(80):
        while True:
            result = (await a.get(f"{base}/recordings")).raise_for_status().json()
            [row] = result["items"]
            assert row["recording_id"] == recording["recording_id"]
            assert row["status"] in {"finalizing", "uploaded"}, row["error"]
            if row["status"] == "uploaded":
                break
            await asyncio.sleep(0.5)
    assert row["raw_file_id"]
    messages = (await a.get(f"/sync/api/v1/channels/{channel_id}/messages")).raise_for_status().json()
    [file] = [
        content["data"] for message in messages["items"] for content in message["contents"]
        if content["type"] == "file/video"
    ]
    assert file["file_id"] == row["raw_file_id"]
    assert file["file_size"] > 0 and file["content_type"] == "video/mp4"
    async with http_frontend(guest_token) as files:
        download = (await files.get(f"/frontend/api/v1/files/download/{row['raw_file_id']}")).raise_for_status()
    assert len(download.content) == file["file_size"] and download.content[4:8] == b"ftyp"
    path = tmp_path / "meeting.mp4"
    path.write_bytes(download.content)
    ffprobe = shutil.which("ffprobe")
    assert ffprobe
    probe = await asyncio.create_subprocess_exec(
        ffprobe, "-v", "error", "-count_frames", "-show_entries", "stream=codec_type,nb_read_frames",
        "-of", "json", str(path), stdout=asyncio.subprocess.PIPE,
    )
    result, _ = await probe.communicate()
    assert probe.returncode == 0
    streams = json.loads(result)["streams"]
    assert sorted(s["codec_type"] for s in streams) == ["audio", "video"]
    assert all(int(s["nb_read_frames"]) > 1 for s in streams)


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.livekit_egress
@pytest.mark.timeout(180)
@pytest.mark.parametrize("transition", [
    "record", "immediate_server", "disconnect", "mute_during_switch", "all_muted", "queue_limit", "rate_limit",
])
async def test_two_devices_direct_then_publish_same_tracks(
    transition: str,
    sync_service, sync_worker, sync_auth_token: str, sync_auth_token_user2: str,
    sync_database: None, company_id: str, unique_id: str, sync_user2_id: str, tmp_path: Path,
) -> None:
    script = tmp_path / "direct.js"
    build = await asyncio.create_subprocess_exec(
        str(_ROOT / "node_modules/.bin/esbuild"),
        str(_ROOT / "apps/sync/ui/_helpers/direct-call.ts"),
        "--bundle", "--format=iife", "--global-name=SyncMedia", f"--outfile={script}",
    )
    assert await build.wait() == 0
    namespace = await seed_namespace_via_repo(require_sync_di(), company_id, f"ns_{unique_id}_pair")
    async with http_owner(sync_auth_token) as a, http_owner(sync_auth_token_user2) as b:
        channel = (await a.post("/sync/api/v1/channels/", json={
            "type": "direct", "namespace": namespace, "member_ids": [sync_user2_id],
            "transcribe_voice_messages": True, "speech_to_chat_enabled": False,
        })).raise_for_status().json()
        invite = {"channel_id": channel["channel_id"]}
        results = await asyncio.gather(*(a.post(f"{_API}/invite", json=invite) for _ in range(2)))
        call, repeated = (response.raise_for_status().json() for response in results)
        assert call == repeated
        assert call["mode"] == "p2p"
        call_id = call["call_id"]
        base = f"{_API}/{call_id}"
        (await b.post(f"{base}/accept")).raise_for_status()
        assert (await a.post(f"{base}/recording/start")).status_code == 409
        async with async_playwright() as driver:
            browser = await driver.chromium.launch(args=[
                "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                "--autoplay-policy=no-user-gesture-required", "--no-proxy-server",
            ])
            try:
                left, right = await asyncio.gather(*(_connect(browser, c, call_id, script) for c in (a, b)))
                pair = (left, right)
                for page in pair:
                    assert await page.evaluate("room.localParticipant.permissions.canPublish") is False
                    assert await page.evaluate("room.localParticipant.permissions.canPublishData") is True
                answerer = await _deliver_ice_first(pair) if transition == "queue_limit" else None
                await left.evaluate("media.start()")
                await left.wait_for_function("() => media.ready")
                for page in pair:
                    assert await page.evaluate("media.pc === null && media.candidateCount === 0")
                mute_during_switch = transition == "mute_during_switch"
                if transition == "immediate_server":
                    await right.evaluate("async () => {media.start(); await media.requireServer()}")
                else:
                    await right.evaluate("media.start()")
                    await asyncio.gather(*(_assert_media(page, "direct") for page in pair))
                    for page in pair:
                        assert await page.evaluate("room.localParticipant.trackPublications.size") == 0
                        assert await page.evaluate("received.length") == 0
                        assert await page.evaluate("async () => SyncMedia.verifiedPath(await media.pc.getStats())")
                    if answerer:
                        assert await answerer.evaluate("candidatesBeforeOffer > 0 && media.candidates.length === 0")
                    if transition == "record":
                        await _measure_media(pair, call["livekit_room_name"], direct=True, folder=tmp_path)
                        await _replay_old_controls(left, right)
                    await left.evaluate("media.device('audio', false, {})")
                    await right.wait_for_function("() => !media.receiving.audio", timeout=6000)
                    assert await right.evaluate("media.route === 'direct' && !routes.includes('switching')")
                    assert await left.evaluate("sources[0].readyState") == "ended"
                    await left.evaluate("media.device('audio', true, {})")
                    await right.wait_for_function("() => media.receiving.audio")
                    await left.evaluate("sources[0] = media.local.get('audio').mediaStreamTrack")
                    if mute_during_switch:
                        # The peer receives the server request before the device update.
                        await left.evaluate("""async () => {
                            const a = media.requireServer();
                            const b = media.requireServer();
                            if (a !== b) throw new Error('Duplicate transition');
                            await Promise.all([a, media.device('audio', false, {})]);
                        }""")
                    elif transition in {"queue_limit", "rate_limit"}:
                        await _pressure_signals(right, drain=transition == "rate_limit")
                    elif transition == "disconnect":
                        await left.evaluate("media.pc.close()")
                    else:
                        await left.evaluate("media.requireServer()")
                await asyncio.gather(_assert_media(left, "sfu"), _assert_media(right, "sfu", muted=mute_during_switch))
                assert (await a.get(base)).json()["mode"] == "sfu"
                for page in pair:
                    assert await page.evaluate("media.pc === null && !routes.includes('failed')")
                    assert await page.evaluate("routes.filter(r => r === 'switching').length") == 1
                    published = await page.evaluate("""sources.map(track =>
                        [...room.localParticipant.trackPublications.values()].some(p => p.track.mediaStreamTrack === track)
                    )""")
                    muted = page is left and mute_during_switch
                    assert published == [not muted, True]
                    assert await page.evaluate("room.localParticipant.trackPublications.size") == sum(published)
                    if muted:
                        assert await page.evaluate("sources[0].readyState") == "ended"
                        assert await right.evaluate("received.map(t => t.kind)") == ["video"]
                if transition == "record":
                    await _measure_media(pair, call["livekit_room_name"], direct=False, folder=tmp_path)
                    async with exclusive_slot("livekit-egress"):
                        await _record_meeting(a, b, call_id, channel["channel_id"], right, sync_auth_token_user2, tmp_path)
                elif transition == "all_muted":
                    for page in pair:
                        await page.evaluate("""async () => {
                            const pubs = [...room.localParticipant.trackPublications.values()];
                            await Promise.all(pubs.map(p => p.track.mute()));
                        }""")
                    di = require_sync_di()
                    lk = livekit_client(di.call_recording_service.calls, di.billing_service)
                    async with asyncio.timeout(7):
                        while True:
                            roster = await lk.participants(call["livekit_room_name"])
                            tracks = [track for person in roster for track in person.tracks]
                            if len(tracks) == 4 and all(track.muted for track in tracks):
                                break
                            await asyncio.sleep(0.1)
                    request_id = await _approve_recording(b, call_id, right)
                    async with asyncio.timeout(6):
                        result = await a.post(f"{base}/recording/start?request_id={request_id}")
                    assert result.status_code == 409
                    assert (await a.get(f"{base}/recordings")).raise_for_status().json()["items"] == []
                    for page in pair:
                        assert await page.evaluate("""!room.isRecording && media.route === 'sfu' &&
                            [...room.localParticipant.trackPublications.values()].every(p => p.isMuted)""")
                elif transition == "immediate_server":
                    for page in pair:
                        assert await page.evaluate("!routes.includes('direct') && media.candidateCount === 0")
                for page in pair:
                    await page.evaluate("async () => {media.close(); await room.disconnect()}")
                    assert await page.evaluate("sources.every(t => t.readyState === 'ended')")
            finally:
                await browser.close()
                for client in (a, b):
                    (await client.post(f"{base}/hangup")).raise_for_status()
