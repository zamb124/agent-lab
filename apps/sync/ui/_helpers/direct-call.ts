/** A single pair of LiveKit participant sessions, with a one-way transition to SFU. */
import type { AudioCaptureOptions, LocalTrack, RemoteParticipant, Room, Track } from 'livekit-client';

type SDK = typeof import('livekit-client');
type Kind = 'audio' | 'video';
type Route = 'waiting' | 'connecting' | 'direct' | 'switching' | 'sfu' | 'closed';
type Signal = 'hello' | 'ready' | 'offer' | 'answer' | 'candidate' | 'devices' | 'server' | 'published';
interface Hooks {
    authorize: (mode: 'p2p' | 'sfu', sid: string, remoteSid?: string) => Promise<boolean>;
    changed: () => void;
    failed: () => void;
}

const TOPIC = 'sync.media.v1';
const MAX_PACKET = 12 * 1024;
// Allow a full trickle-ICE burst plus SDP and device updates, even while the
// browser is awaiting setRemoteDescription. Bound both retained bytes and work.
const MAX_CANDIDATES = 64;
const MAX_PENDING_SIGNALS = MAX_CANDIDATES + 16;
const MAX_SIGNALS_PER_SECOND = 128;
const encoder = new TextEncoder();
const decoder = new TextDecoder('utf-8', { fatal: true });

function record(value: unknown): value is Record<string, unknown> {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/** Only non-relayed candidate pairs are eligible. Missing stats are inconclusive. */
export function verifiedPath(stats: RTCStatsReport): boolean {
    let count = 0;
    for (const transport of stats.values()) {
        if (transport.type !== 'transport') continue;
        if (!transport.selectedCandidatePairId) return false;
        const pair = stats.get(transport.selectedCandidatePairId);
        if (pair?.type !== 'candidate-pair' || pair.state !== 'succeeded') return false;
        const local = stats.get(pair.localCandidateId);
        const remote = stats.get(pair.remoteCandidateId);
        if (local?.type !== 'local-candidate' || remote?.type !== 'remote-candidate') return false;
        if (![local, remote].every(c => ['host', 'srflx', 'prflx'].includes(c.candidateType))) return false;
        count++;
    }
    return count > 0;
}

/** Bind native remote tracks using the same lifecycle as LiveKit's attach / detach. */
export class PeerTrack {
    get source() { return this.mediaStreamTrack.kind === 'audio' ? 'microphone' : 'camera'; }
    constructor(readonly mediaStreamTrack: MediaStreamTrack) {}
    attach(element: HTMLMediaElement = new Audio()): HTMLMediaElement {
        element.autoplay = true;
        element.srcObject = new MediaStream([this.mediaStreamTrack]);
        return element;
    }
    detach(element: HTMLMediaElement) {
        element.pause();
        element.srcObject = null;
    }
}

export type PlaybackTrack = Track | PeerTrack;

export class DirectCall {
    route: Route = 'waiting';
    readonly local = new Map<Kind, LocalTrack>();
    readonly remote = new Map<Kind, PeerTrack>();
    readonly receiving = { audio: false, video: false };
    private peerSid = '';
    private ready = false;
    private negotiating = false;
    private verified = false;
    private ended = false;
    private peerPublished = false;
    private peerReady = false;
    private sent = 0;
    private received = 0;
    private readonly packets = new Map<Kind, number>();
    private readonly trackListeners = new AbortController();
    private pc: RTCPeerConnection | null = null;
    private senders = new Map<Kind, RTCRtpSender>();
    private candidates: RTCIceCandidateInit[] = [];
    private candidateCount = 0;
    private deadline?: number;
    private monitor?: number;
    private expiry?: number;
    private switchTask?: Promise<void>;
    private queue = Promise.resolve();
    private pendingSignals = 0;
    private signalWindowEnd = 0;
    private signalCount = 0;
    private pollBusy = false;
    private readonly sid: string;

    constructor(
        private readonly sdk: SDK,
        private readonly room: Room,
        private readonly peer: string,
        private readonly stun: string[],
        private readonly hooks: Hooks,
    ) {
        this.sid = room.localParticipant.sid;
    }

    start() {
        const ev = this.sdk.RoomEvent;
        this.room.on(ev.DataReceived, this.onData);
        this.room.on(ev.ParticipantConnected, this.roster);
        this.room.on(ev.ParticipantDisconnected, this.roster);
        this.room.on(ev.TrackPublished, this.onPublication);
        this.room.on(ev.Reconnecting, this.interrupt);
        this.room.on(ev.Reconnected, this.recover);
        this.roster();
    }

    private arm(ms: number) {
        window.clearTimeout(this.deadline);
        this.deadline = window.setTimeout(() => this.toServer(), ms);
    }

    private update(route: Route) {
        this.route = route;
        this.hooks.changed();
    }

    private interrupt = () => {
        window.clearTimeout(this.expiry);
        window.clearTimeout(this.deadline);
        this.releasePeer();
        this.update('switching');
        this.expiry = window.setTimeout(() => this.fail(), 10000);
    };

    private recover = () => {
        window.clearTimeout(this.expiry);
        this.toServer();
    };

    private onPublication = () => this.toServer();

    private roster = () => {
        const others = this.room.remoteParticipants;
        const other = others.get(this.peer);
        if (others.size > 1 || (others.size === 1 && !other)
            || (this.peerSid && other?.sid !== this.peerSid)
            || other?.permissions?.canPublish || other?.trackPublications.size) {
            this.releasePeer();
            this.toServer();
            return;
        }
        if (!other?.sid) return;
        this.peerSid = other.sid;
        if (this.negotiating || this.switchTask || this.ended) return;
        this.negotiating = true;
        this.arm(15000);
        void this.hooks.authorize('p2p', this.sid, this.peerSid).then(async allowed => {
            if (this.ended || this.switchTask) return;
            if (!allowed) return this.toServer();
            this.ready = true;
            await this.send('hello');
            if (this.peerReady) await this.offer();
        }).catch(() => this.toServer());
    };

    private async send(kind: Signal, data: unknown = null) {
        if (this.ended || !this.peerSid || !this.peer ||
            this.room.remoteParticipants.get(this.peer)?.sid !== this.peerSid) return;
        const bytes = encoder.encode(JSON.stringify({
            kind, data, from: this.sid, to: this.peerSid, sequence: ++this.sent,
        }));
        if (bytes.length > MAX_PACKET) throw new Error('Description exceeds packet limit');
        await this.room.localParticipant.publishData(bytes, {
            topic: TOPIC, reliable: true, destinationIdentities: [this.peer],
        });
    }

    private onData = (bytes: Uint8Array, from?: RemoteParticipant, _kind?: unknown, topic?: string) => {
        if (this.ended || !from || from.identity !== this.peer || from.sid !== this.peerSid
            || topic !== TOPIC || bytes.length > MAX_PACKET) return;
        const now = performance.now();
        if (now >= this.signalWindowEnd) {
            this.signalWindowEnd = now + 1000;
            this.signalCount = 0;
        }
        if (this.pendingSignals >= MAX_PENDING_SIGNALS || ++this.signalCount > MAX_SIGNALS_PER_SECOND) {
            if (!this.switchTask) this.toServer();
            return;
        }
        this.pendingSignals++;
        this.queue = this.queue.then(async () => {
            if (this.ended || this.route === 'sfu' || from.sid !== this.peerSid) return;
            const msg: unknown = JSON.parse(decoder.decode(bytes));
            if (!record(msg) || msg.from !== this.peerSid || msg.to !== this.sid
                || typeof msg.sequence !== 'number' || !Number.isSafeInteger(msg.sequence)
                || msg.sequence <= this.received) return;
            this.received = msg.sequence;
            const data = msg.data;
            // A mute can race promotion. Wait for the sources actually published by this SID,
            // even if the previous device announcement preceded the switch.
            if (msg.kind === 'devices' || msg.kind === 'published') {
                if (!record(data) || typeof data.audio !== 'boolean' || typeof data.video !== 'boolean') return;
                if (msg.kind === 'devices' && (!this.ready || !this.peerReady || this.peerPublished)) return;
                for (const kind of ['audio', 'video'] as const) {
                    const active = data[kind] === true;
                    if (this.receiving[kind] !== active) this.packets.delete(kind);
                    this.receiving[kind] = active;
                }
                this.hooks.changed();
                if (msg.kind === 'devices') return;
                this.peerPublished = true;
            }
            if (msg.kind === 'server' || msg.kind === 'published') {
                this.toServer();
                return;
            }
            if (this.switchTask) return;
            if (msg.kind === 'hello' || msg.kind === 'ready') {
                this.peerReady = true;
                if (!this.ready) return;
                if (msg.kind === 'hello') await this.send('ready');
                await this.offer();
                return;
            }
            if (!this.ready || !this.peerReady) return;
            if (msg.kind === 'candidate' && record(data) && typeof data.candidate === 'string') {
                if (++this.candidateCount > MAX_CANDIDATES) throw new Error('Too many candidates');
                const ice = { candidate: data.candidate, sdpMid: typeof data.sdpMid === 'string' ? data.sdpMid : null };
                if (this.pc?.remoteDescription) await this.pc.addIceCandidate(ice);
                else this.candidates.push(ice);
                return;
            }
            if (typeof data !== 'string') return;
            if (msg.kind === 'offer' && this.sid > this.peerSid && !this.pc) {
                const pc = this.createPeer();
                await pc.setRemoteDescription({type: 'offer', sdp: data});
                for (const t of pc.getTransceivers()) {
                    t.direction = 'sendrecv';
                    this.senders.set(t.receiver.track.kind === 'audio' ? 'audio' : 'video', t.sender);
                }
                await pc.setLocalDescription();
                await this.send('answer', pc.localDescription?.sdp);
            } else if (msg.kind === 'answer' && this.pc?.signalingState === 'have-local-offer') {
                await this.pc.setRemoteDescription({type: 'answer', sdp: data});
            } else return;
            for (const ice of this.candidates.splice(0)) await this.pc?.addIceCandidate(ice);
        }).catch(() => this.toServer()).finally(() => { this.pendingSignals--; });
    };

    private async offer() {
        if (this.sid >= this.peerSid || this.pc || this.switchTask || this.ended) return;
        const pc = this.createPeer();
        for (const kind of ['audio', 'video'] as const) {
            this.senders.set(kind, pc.addTransceiver(kind, {direction: 'sendrecv'}).sender);
        }
        await pc.setLocalDescription();
        await this.send('offer', pc.localDescription?.sdp);
    }

    private createPeer() {
        const pc = new RTCPeerConnection({
            bundlePolicy: 'max-bundle',
            iceServers: this.stun.length ? [{urls: this.stun}] : [],
        });
        this.pc = pc;
        this.update('connecting');
        this.arm(3000);
        pc.onicecandidate = e => {
            if (e.candidate) void this.send('candidate', e.candidate.toJSON()).catch(() => this.toServer());
        };
        pc.ontrack = ({track}) => {
            if (pc !== this.pc) return;
            this.remote.set(track.kind === 'audio' ? 'audio' : 'video', new PeerTrack(track));
            this.hooks.changed();
        };
        pc.onconnectionstatechange = () => {
            if (pc !== this.pc) return;
            if (pc.connectionState === 'connected') void this.verify(pc).catch(() => this.toServer());
            if (pc.connectionState === 'failed') this.toServer();
            if (pc.connectionState === 'disconnected') this.arm(1500);
        };
        return pc;
    }

    private async verify(pc: RTCPeerConnection) {
        const path = verifiedPath(await pc.getStats());
        if (pc !== this.pc || this.switchTask) return;
        if (!path) return this.toServer();
        window.clearTimeout(this.deadline);
        if (this.verified) return;
        this.verified = true;
        await this.syncTracks();
        if (pc !== this.pc || this.switchTask) return;
        this.update('direct');
        this.monitor = window.setInterval(() => {
            if (this.pollBusy || this.switchTask || this.ended) return;
            this.pollBusy = true;
            void this.checkPair(pc).catch(() => this.fail()).finally(() => { this.pollBusy = false; });
        }, 8000);
    }

    private async checkPair(pc: RTCPeerConnection) {
        if (pc !== this.pc || this.ended) return;
        if (pc.connectionState === 'closed' || pc.connectionState === 'failed') return this.toServer();
        const stats = await pc.getStats();
        if (pc !== this.pc || this.ended || this.switchTask) return;
        if (!verifiedPath(stats)) return this.toServer();
        for (const kind of ['audio', 'video'] as const) {
            if (!this.receiving[kind]) continue;
            let packets = 0;
            for (const stat of stats.values()) {
                if (stat.type === 'inbound-rtp' && stat.kind === kind) packets += stat.packetsReceived;
            }
            if (this.packets.get(kind) === packets) return this.toServer();
            this.packets.set(kind, packets);
        }
        if (!await this.hooks.authorize('p2p', this.sid, this.peerSid)) this.toServer();
    }

    private async syncTracks() {
        if (!this.verified) return;
        for (const [kind, sender] of this.senders) {
            await sender.replaceTrack(this.local.get(kind)?.mediaStreamTrack ?? null);
        }
        await this.send('devices', { audio: this.local.has('audio'), video: this.local.has('video') });
    }

    async device(kind: Kind, enable: boolean, audio: AudioCaptureOptions, deviceId?: string) {
        const previousTrack = this.local.get(kind);
        if (!enable) {
            previousTrack?.stop();
            this.local.delete(kind);
        } else {
            const device = deviceId ? { deviceId } : {};
            const track = kind === 'audio'
                ? await this.sdk.createLocalAudioTrack({ ...audio, ...device })
                : await this.sdk.createLocalVideoTrack(device);
            if (this.ended) {
                track.stop();
                return;
            }
            if (this.switchTask) {
                try {
                    await this.switchTask;
                    if (this.ended) {
                        track.stop();
                        return;
                    }
                    const participant = this.room.localParticipant;
                    if (previousTrack) await participant.unpublishTrack(previousTrack);
                    await participant.publishTrack(track);
                } catch (error) {
                    track.stop();
                    throw error;
                }
                return;
            }
            previousTrack?.stop();
            this.local.set(kind, track);
            track.mediaStreamTrack.addEventListener('ended', () => {
                if (this.local.get(kind) === track) void this.device(kind, false, audio);
            }, { once: true, signal: this.trackListeners.signal });
        }
        this.hooks.changed();
        await this.syncTracks().catch(() => this.toServer());
    }

    toServer() {
        if (!this.ended) void this.requireServer().catch(() => undefined);
    }

    requireServer(): Promise<void> {
        if (this.ended) return Promise.reject(new Error('Closed'));
        this.switchTask ??= this.promote().catch(error => {
            this.fail();
            throw error;
        });
        return this.switchTask;
    }

    private async promote() {
        this.update('switching');
        // Reserve a fresh budget for final device and publication confirmations.
        this.signalWindowEnd = 0;
        window.clearTimeout(this.expiry);
        window.clearTimeout(this.deadline);
        window.clearInterval(this.monitor);
        this.expiry = window.setTimeout(() => this.fail(), 8000);
        await this.send('server');
        const me = this.room.localParticipant;
        await this.hooks.authorize('sfu', me.sid, this.peerSid || undefined);
        const until = performance.now() + 5500;
        const wait = async (test: () => boolean) => {
            while (!test()) {
                if (this.ended || performance.now() >= until) throw new Error('Media transition expired');
                await new Promise(resolve => window.setTimeout(resolve, 40));
            }
            if (this.ended) throw new Error('Call ended');
        };
        await wait(() => me.permissions?.canPublish === true);
        this.trackListeners.abort();
        for (const track of this.local.values()) {
            if (this.ended) throw new Error('Call ended');
            if (track.mediaStreamTrack.readyState === 'live') await me.publishTrack(track);
        }
        await this.send('published', {
            audio: !!me.getTrackPublication(this.sdk.Track.Source.Microphone)?.track,
            video: !!me.getTrackPublication(this.sdk.Track.Source.Camera)?.track,
        });
        if (this.peerSid) {
            await wait(() => {
                const other = this.room.remoteParticipants.get(this.peer);
                if (!other || other.sid !== this.peerSid) return true;
                if (!this.peerPublished && !other.permissions?.canPublish) return false;
                return (!this.receiving.audio || !!other.getTrackPublication(this.sdk.Track.Source.Microphone)?.track)
                    && (!this.receiving.video || !!other.getTrackPublication(this.sdk.Track.Source.Camera)?.track);
            });
        }
        window.clearTimeout(this.expiry);
        this.detach();
        this.releasePeer();
        this.local.clear();
        this.update('sfu');
    }

    private releasePeer() {
        this.pc?.close();
        this.pc = null;
        this.verified = false;
        this.senders.clear();
        this.candidates.length = 0;
        this.remote.clear();
        window.clearInterval(this.monitor);
        this.hooks.changed();
    }

    private detach() {
        const ev = this.sdk.RoomEvent;
        this.room.off(ev.DataReceived, this.onData);
        this.room.off(ev.ParticipantConnected, this.roster);
        this.room.off(ev.ParticipantDisconnected, this.roster);
        this.room.off(ev.TrackPublished, this.onPublication);
        this.room.off(ev.Reconnecting, this.interrupt);
        this.room.off(ev.Reconnected, this.recover);
    }

    private fail() {
        if (this.ended) return;
        this.close();
        this.hooks.failed();
    }

    close() {
        this.ended = true;
        this.trackListeners.abort();
        this.detach();
        this.releasePeer();
        window.clearTimeout(this.deadline);
        window.clearTimeout(this.expiry);
        for (const track of this.local.values()) track.stop();
        this.local.clear();
        this.route = 'closed';
    }
}
