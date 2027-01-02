import { API_URL } from "@/lib/api";

export type CallState = "connecting" | "listening" | "thinking" | "speaking";

/** Sent only after the booking is in the database. */
export type SavedBooking = {
  id: string;
  hospital: string;
  department: string;
  doctor: string;
  start_time: string;
};

/**
 * Whether the receptionist is waiting for the PIN, and the digits it heard so far. With
 * `check`, all four are here and the patient must say if they are right.
 */
export type PinState = { open: boolean; digits: string; check: boolean };

/** Messages that the backend sends during a call. */
export type ServerMessage =
  | { type: "state"; state: CallState }
  | { type: "patient"; final: boolean; text: string }
  | { type: "receptionist"; id: number; text: string }
  | { type: "interrupted"; id: number; text: string }
  | ({ type: "pin" } & PinState)
  | ({ type: "booked" } & SavedBooking)
  | { type: "ended"; reason: string };

type Handlers = {
  onMessage: (message: ServerMessage) => void;
  /** The call is over. `problem` is set when the patient should be told why. */
  onEnd: (problem: string | null) => void;
};

const PING_MS = 1000;
const ICE_WAIT_MS = 2000;
const CONNECT_LIMIT_MS = 15_000;
const LOST_CALL = "The call was lost. Please check your connection and try again.";

const END_REASONS: Record<string, string> = {
  silence: "The call ended because we could not hear you.",
  time_limit: "The call reached its 5 minute limit. You can start a new one.",
  speech_unavailable:
    "The voice service is not working right now. Please try again later.",
  error:
    "Something went wrong, so the call ended. Please check your appointment before booking again.",
};

export class CallProblem extends Error {}

/** One call over WebRTC. The microphone is always released when it ends. */
export class VoiceCallConnection {
  private peer = new RTCPeerConnection();
  private channel = this.peer.createDataChannel("call");
  private speaker = new Audio();
  private microphone: MediaStream | null = null;
  private meter: DelayMeter | null = null;
  private pings: number | undefined;
  private connectTimer: number | undefined;
  private ended = false;

  constructor(private handlers: Handlers) {}

  get active() {
    return !this.ended;
  }

  async start() {
    try {
      const microphone = await openMicrophone();
      if (this.ended) return stopTracks(microphone);
      this.microphone = microphone;
      this.listenToPeer();
      this.peer.addTrack(microphone.getAudioTracks()[0], microphone);
      await this.dial();
    } catch (error) {
      this.end(
        error instanceof CallProblem
          ? error.message
          : "We could not reach the receptionist. Please try again.",
      );
    }
  }

  mute(muted: boolean) {
    this.microphone?.getAudioTracks().forEach((track) => {
      track.enabled = !muted;
    });
  }

  /** Goes straight to the server over the encrypted call, and never into the transcript. */
  sendPin(digits: string) {
    this.send({ type: "pin", digits });
  }

  /** So that the call is not ended for silence. Never says which key it was. */
  sendTyping() {
    this.send({ type: "typing" });
  }

  /** Safe to call more than once. */
  end(problem: string | null = null) {
    if (this.ended) return;
    this.ended = true;
    window.clearInterval(this.pings);
    window.clearTimeout(this.connectTimer);
    this.send({ type: "end" });
    this.meter?.stop();
    if (this.microphone) stopTracks(this.microphone);
    this.speaker.srcObject = null;
    // Leaves a moment for the "end" message. If it is lost, the server notices anyway.
    window.setTimeout(() => this.peer.close(), 200);
    this.handlers.onEnd(problem);
  }

  private async dial() {
    await this.peer.setLocalDescription(await this.peer.createOffer());
    await this.addressesFound();
    if (this.ended) return;
    const response = await fetch(`${API_URL}/voice/calls`, {
      method: "POST",
      // Other websites cannot add the second header, which protects against CSRF.
      headers: { "Content-Type": "application/json", "X-Dashboard-Request": "1" },
      body: JSON.stringify({ sdp: this.peer.localDescription?.sdp }),
      signal: AbortSignal.timeout(CONNECT_LIMIT_MS),
    });
    const body: { sdp?: string; message?: string } = await response.json();
    if (this.ended) return;
    if (!response.ok || !body.sdp) {
      throw new CallProblem(body.message ?? "The call could not be started.");
    }
    await this.peer.setRemoteDescription({ type: "answer", sdp: body.sdp });
    this.connectTimer = window.setTimeout(
      () => this.end(LOST_CALL),
      CONNECT_LIMIT_MS,
    );
  }

  private listenToPeer() {
    this.peer.ontrack = ({ track }) => {
      const stream = new MediaStream([track]);
      this.speaker.srcObject = stream;
      this.speaker.play().catch(() => {
        this.end("Your browser blocked the sound. Please allow it and try again.");
      });
      if (this.microphone) {
        this.meter = new DelayMeter(this.microphone, stream, (ms) =>
          this.send({ type: "delay", ms }),
        );
      }
    };
    this.peer.onconnectionstatechange = () => {
      if (["failed", "closed"].includes(this.peer.connectionState)) {
        this.end(LOST_CALL);
      }
    };
    this.channel.onopen = () => {
      window.clearTimeout(this.connectTimer);
      const ping = () => this.channel.send("ping");
      ping();
      this.pings = window.setInterval(ping, PING_MS);
    };
    this.channel.onclose = () => this.end(LOST_CALL);
    this.channel.onmessage = ({ data }) => {
      const message: ServerMessage | { type: "signalling" } = JSON.parse(data);
      if (message.type === "signalling") return;
      // A booking saved in the last moment of a call is still worth showing.
      if (this.ended && message.type !== "booked") return;
      if (message.type === "ended") {
        this.end(END_REASONS[message.reason] ?? LOST_CALL);
      } else {
        this.handlers.onMessage(message);
      }
    };
  }

  /** Our offer contains all network addresses, so no later messages are needed. */
  private addressesFound() {
    return new Promise<void>((resolve) => {
      const check = () => {
        if (this.peer.iceGatheringState === "complete") resolve();
      };
      this.peer.addEventListener("icegatheringstatechange", check);
      window.setTimeout(resolve, ICE_WAIT_MS);
      check();
    });
  }

  private send(message: object) {
    if (this.channel.readyState === "open") {
      this.channel.send(JSON.stringify(message));
    }
  }
}

async function openMicrophone(): Promise<MediaStream> {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new CallProblem(
      "This browser cannot use the microphone here. Open the page on localhost or over HTTPS.",
    );
  }
  try {
    return await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
  } catch (error) {
    const name = error instanceof DOMException ? error.name : "";
    if (name === "NotAllowedError") {
      throw new CallProblem(
        "The microphone is blocked. Click the icon next to the web address, allow the microphone, and try again. On a Mac, also check System Settings, Privacy & Security, Microphone.",
      );
    }
    if (name === "NotFoundError") {
      throw new CallProblem(
        "No microphone was found. Connect one and try again.",
      );
    }
    if (name === "NotReadableError") {
      throw new CallProblem(
        "Another app is using the microphone. Close it and try again.",
      );
    }
    throw new CallProblem("The microphone could not be started.");
  }
}

function stopTracks(stream: MediaStream) {
  stream.getTracks().forEach((track) => track.stop());
}

const CHECK_MS = 10;
const LOUD = 0.012;
const QUIET_GAP_MS = 300;

/**
 * Measures the delay that the patient really notices: from the last sound they make to the
 * first sound of the reply. It only looks at loudness and keeps no audio.
 */
class DelayMeter {
  private context = new AudioContext();
  private timer: number;
  private patientLoudAt = 0;
  private loudChecks = 0;
  private replyLoudAt = 0;

  constructor(
    microphone: MediaStream,
    reply: MediaStream,
    private onDelay: (ms: number) => void,
  ) {
    void this.context.resume();
    const patientLevel = this.levelOf(microphone);
    const replyLevel = this.levelOf(reply);
    this.timer = window.setInterval(() => {
      const now = performance.now();
      if (replyLevel() > LOUD) {
        const firstSound = now - this.replyLoudAt > QUIET_GAP_MS;
        if (firstSound && this.patientLoudAt > this.replyLoudAt) {
          const speakerDelay = (this.context.outputLatency || 0) * 1000;
          this.onDelay(Math.round(now - this.patientLoudAt + speakerDelay));
        }
        this.replyLoudAt = now;
      }
      // A single loud moment is a click, not speech.
      this.loudChecks = patientLevel() > LOUD ? this.loudChecks + 1 : 0;
      if (this.loudChecks >= 3) this.patientLoudAt = now;
    }, CHECK_MS);
  }

  stop() {
    window.clearInterval(this.timer);
    void this.context.close();
  }

  private levelOf(stream: MediaStream) {
    const analyser = this.context.createAnalyser();
    analyser.fftSize = 512;
    this.context.createMediaStreamSource(stream).connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    return () => {
      analyser.getFloatTimeDomainData(samples);
      const total = samples.reduce((sum, sample) => sum + sample * sample, 0);
      return Math.sqrt(total / samples.length);
    };
  }
}
